#!/usr/bin/env python3
"""Fetch and validate public PGP or SSH keys, then update one README section."""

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
    """An expected, user-correctable action failure."""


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
        url, headers={"User-Agent": "public-key-readme-github-action/1.0"}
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
        raise ActionError(
            f"Key download timed out after {DOWNLOAD_TIMEOUT_SECONDS} seconds."
        ) from exc

    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ActionError("Downloaded key exceeds the 5 MiB limit.")
    try:
        return data.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ActionError("The URL did not return ASCII content.") from exc


def run_validator(command: list[str], missing_tool_message: str, timeout_message: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=20
        )
    except FileNotFoundError as exc:
        raise ActionError(missing_tool_message) from exc
    except subprocess.TimeoutExpired as exc:
        raise ActionError(timeout_message) from exc


def validate_pgp(content: str) -> str:
    blocks = PUBLIC_KEY_RE.findall(content)
    if not blocks:
        raise ActionError(
            "The download contains no ASCII-armored PGP public-key block."
        )
    if "-----BEGIN PGP PRIVATE KEY BLOCK-----" in content:
        raise ActionError("Private-key armor was found; only public keys are accepted.")

    remainder = PUBLIC_KEY_RE.sub("", content)
    if remainder.strip():
        raise ActionError(
            "The download contains content outside the PGP public-key block(s). "
            "Provide a URL that returns only ASCII-armored public keys."
        )

    normalized = "\n\n".join(block.strip() for block in blocks) + "\n"
    with tempfile.TemporaryDirectory() as gnupg_home, tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", suffix=".asc"
    ) as key_file:
        key_file.write(normalized)
        key_file.flush()
        result = run_validator(
            [
                "gpg", "--homedir", gnupg_home, "--batch", "--no-options", "--with-colons",
                "--import-options", "show-only", "--dry-run",
                "--import", key_file.name,
            ],
            "GnuPG (gpg) is required to validate PGP keys but was not found.",
            "GnuPG timed out while validating the PGP key.",
        )

    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        detail = lines[-1] if lines else "unknown GnuPG error"
        raise ActionError(f"The downloaded PGP key is invalid: {detail}")
    if not any(line.startswith("pub:") for line in result.stdout.splitlines()):
        raise ActionError("GnuPG did not identify any public keys in the download.")
    return normalized


def validate_ssh(content: str) -> str:
    """Validate each non-comment authorized-key line with OpenSSH ssh-keygen."""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    key_lines = [line for line in lines if not line.startswith("#")]
    if not key_lines:
        raise ActionError("The download contains no SSH public keys.")

    normalized_lines: list[str] = []
    for number, line in enumerate(key_lines, start=1):
        # Reject private-key containers and obvious non-public-key material.
        if "PRIVATE KEY" in line.upper():
            raise ActionError("Private-key material was found; only SSH public keys are accepted.")

        with tempfile.NamedTemporaryFile(
            mode="w", encoding="ascii", suffix=".pub"
        ) as key_file:
            key_file.write(line + "\n")
            key_file.flush()
            result = run_validator(
                ["ssh-keygen", "-lf", key_file.name],
                "OpenSSH ssh-keygen is required to validate SSH keys but was not found.",
                "ssh-keygen timed out while validating an SSH key.",
            )

        if result.returncode != 0:
            detail_lines = (result.stderr or result.stdout).strip().splitlines()
            detail = detail_lines[-1] if detail_lines else "unrecognized SSH public-key format"
            raise ActionError(f"Invalid SSH public key on entry {number}: {detail}")
        normalized_lines.append(line)

    # Retain key lines, comments, and their order while normalizing line endings.
    return "\n".join(lines) + "\n"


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
        raise ActionError(
            "Markers are out of order: start_marker must precede end_marker."
        )

    replacement = (
        f"{start_marker}\n\n```text\n{key_content.rstrip()}\n```\n{end_marker}"
    )
    updated = original[:start] + replacement + original[end + len(end_marker):]
    if updated == original:
        print(f"README section is already up to date: {readme_path}")
        return False

    readme_path.write_text(updated, encoding="utf-8")
    print(f"Updated public-key section in {readme_path}")
    return True


def main() -> int:
    try:
        key_url = required_env("KEY_URL")
        key_type = os.environ.get("KEY_TYPE", "pgp").strip().lower()
        readme = Path(os.environ.get("README", "README.md").strip() or "README.md")
        start_marker = os.environ.get("START_MARKER", "<!-- PUBLIC-KEY:START -->")
        end_marker = os.environ.get("END_MARKER", "<!-- PUBLIC-KEY:END -->")

        downloaded = download_key(key_url)
        if key_type == "pgp":
            key_content = validate_pgp(downloaded)
        elif key_type == "ssh":
            key_content = validate_ssh(downloaded)
        else:
            raise ActionError(
                f"Unsupported key_type '{key_type}'. Supported values are 'pgp' and 'ssh'."
            )

        replace_section(readme, start_marker, end_marker, key_content)
        return 0
    except ActionError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"::error::Could not update README: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
