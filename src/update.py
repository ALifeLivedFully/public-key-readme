#!/usr/bin/env python3
"""Fetch and validate public OpenPGP keys, then replace one README section."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MAX_DOWNLOAD_BYTES = 5 * 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 30
PUBLIC_KEY_RE = re.compile(
    r"-----BEGIN PGP PUBLIC KEY BLOCK-----\s*.*?-----END PGP PUBLIC KEY BLOCK-----",
    re.DOTALL,
)


class ActionError(Exception):
    pass


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ActionError(f"Required environment variable {name} is empty.")
    return value


def download_key(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ActionError("key_url must be an absolute HTTP or HTTPS URL.")

    request = urllib.request.Request(
        url, headers={"User-Agent": "pgp-readme-github-action/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            if urllib.parse.urlparse(response.geturl()).scheme not in {"http", "https"}:
                raise ActionError("The key URL redirected to a non-HTTP(S) URL.")
            data = response.read(MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ActionError(f"Key download failed: HTTP {exc.code} ({exc.reason}).") from exc
    except urllib.error.URLError as exc:
        raise ActionError(f"Could not download key: {exc.reason}.") from exc
    except TimeoutError as exc:
        raise ActionError(f"Key download timed out after {DOWNLOAD_TIMEOUT_SECONDS} seconds.") from exc

    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ActionError("Downloaded key exceeds the 5 MiB limit.")
    try:
        return data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ActionError("The URL did not return ASCII-armored key content.") from exc


def validate_public_keys(content: str) -> str:
    blocks = PUBLIC_KEY_RE.findall(content)
    if not blocks:
        raise ActionError("The download contains no ASCII-armored PGP public-key block.")
    if "-----BEGIN PGP PRIVATE KEY BLOCK-----" in content:
        raise ActionError("Private-key armor was found; only public keys are accepted.")

    remainder = PUBLIC_KEY_RE.sub("", content)
    if remainder.strip():
        raise ActionError(
            "The download contains content outside the public-key block(s). "
            "Provide a URL that returns only ASCII-armored public keys."
        )

    normalized = "\n\n".join(block.strip() for block in blocks) + "\n"

    # GnuPG parses the OpenPGP data without importing it into the runner's keyring.
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", suffix=".asc") as key_file:
        key_file.write(normalized)
        key_file.flush()
        try:
            result = subprocess.run(
                [
                    "gpg", "--batch", "--no-options", "--with-colons",
                    "--import-options", "show-only", "--dry-run",
                    "--import", key_file.name,
                ],
                capture_output=True, text=True, check=False, timeout=20,
            )
        except FileNotFoundError as exc:
            raise ActionError("GnuPG (gpg) is required but was not found on the runner.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ActionError("GnuPG timed out while validating the key.") from exc

    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        detail = lines[-1] if lines else "unknown GnuPG error"
        raise ActionError(f"The downloaded PGP key is invalid: {detail}")
    if not any(line.startswith("pub:") for line in result.stdout.splitlines()):
        raise ActionError("GnuPG did not identify any public keys in the download.")

    return normalized


def replace_section(
    readme_path: Path, start_marker: str, end_marker: str, key_content: str
) -> bool:
    if not start_marker or not end_marker:
        raise ActionError("Both start_marker and end_marker must be non-empty.")
    if start_marker == end_marker:
        raise ActionError("start_marker and end_marker must be different.")

    try:
        original = readme_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ActionError(f"README file not found: {readme_path}") from exc
    except UnicodeDecodeError as exc:
        raise ActionError(f"README is not valid UTF-8: {readme_path}") from exc

    start_count = original.count(start_marker)
    end_count = original.count(end_marker)
    if start_count != 1:
        reason = "not found" if start_count == 0 else f"found {start_count} times"
        raise ActionError(f"Start marker {reason} in {readme_path}: {start_marker}")
    if end_count != 1:
        reason = "not found" if end_count == 0 else f"found {end_count} times"
        raise ActionError(f"End marker {reason} in {readme_path}: {end_marker}")

    start = original.index(start_marker)
    end = original.index(end_marker)
    if start >= end:
        raise ActionError("Markers are out of order: start_marker must precede end_marker.")

    replacement = (
        f"{start_marker}\n\n```text\n{key_content.rstrip()}\n```\n{end_marker}"
    )
    updated = original[:start] + replacement + original[end + len(end_marker):]
    if updated == original:
        print(f"README section is already up to date: {readme_path}")
        return False

    readme_path.write_text(updated, encoding="utf-8")
    print(f"Updated PGP key section in {readme_path}")
    return True


def main() -> int:
    try:
        key_url = required_env("KEY_URL")
        readme = Path(os.environ.get("README", "README.md").strip() or "README.md")
        start_marker = os.environ.get("START_MARKER", "<!-- PGP-KEY:START -->")
        end_marker = os.environ.get("END_MARKER", "<!-- PGP-KEY:END -->")
        key = validate_public_keys(download_key(key_url))
        replace_section(readme, start_marker, end_marker, key)
        return 0
    except ActionError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"::error::Could not update README: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
