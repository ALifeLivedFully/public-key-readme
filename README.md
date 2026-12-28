# Public Key README

Automatically publish PGP or SSH public keys in your GitHub README from any publicly accessible URL.

Public Key README is a reusable GitHub Action that downloads public-key files, validates them, and inserts their contents into designated README sections. Use it to keep personal, work, or project keys up to date without manually editing your profile.

## Features

- **URL independent:** Retrieve keys from any publicly accessible HTTP or HTTPS URL.
- **PGP and SSH support:** Supports ASCII-armored OpenPGP public keys and OpenSSH public keys.
- **Multiple sections:** Maintain separate sections for personal, work, or other keys.
- **Multiple keys per URL:** Supports multiple PGP public-key blocks or multiple SSH public-key entries.
- **Configurable markers:** Choose exactly where each key appears.
- **Validation:** Uses GnuPG for PGP keys and `ssh-keygen` for SSH keys.
- **No unnecessary changes:** Leaves the README untouched when the selected section has not changed.
- **No API tokens:** Public key retrieval does not require authentication.

## Usage

Add the action to a GitHub Actions workflow:

```yaml
name: Update public keys

on:
  schedule:
    - cron: '0 0 * * 1'
  workflow_dispatch:

permissions:
  contents: write

jobs:
  update-keys:
    runs-on: ubuntu-latest

    steps:
      - uses: actions/checkout@v4

      - name: Update personal PGP key
        uses: OWNER/REPOSITORY@v1
        with:
          key_url: https://keybase.io/alifelivedfully/pgp_keys.asc
          key_type: pgp
          start_marker: '<!-- PERSONAL-PGP:START -->'
          end_marker: '<!-- PERSONAL-PGP:END -->'

      - name: Update work SSH keys
        uses: OWNER/REPOSITORY@v1
        with:
          key_url: https://example.com/authorized_keys
          key_type: ssh
          start_marker: '<!-- WORK-SSH:START -->'
          end_marker: '<!-- WORK-SSH:END -->'

      - name: Commit changes
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add README.md
          git diff --cached --quiet || (
            git commit -m "Update public keys" &&
            git push
          )
```

Replace `OWNER/REPOSITORY` with the action's actual GitHub repository. The example URLs and markers are placeholders.

Each invocation updates one section. You can invoke the action as many times as needed to maintain different keys in the same README.

## README markers

Add a unique pair of markers around each section you want the action to manage:

```markdown
## Personal PGP Key

<!-- PERSONAL-PGP:START -->
<!-- PERSONAL-PGP:END -->

## Work SSH Keys

<!-- WORK-SSH:START -->
<!-- WORK-SSH:END -->
```

The action replaces only the content between the selected markers. Everything outside that section remains untouched. The downloaded key is placed inside a fenced `text` code block.

Markers must each appear exactly once in the README, and the start marker must precede the end marker. Missing, duplicated, or incorrectly ordered markers cause the action to fail with an error.

## Inputs

| Input | Required | Default | Description |
|---|---|---|---|
| `key_url` | Yes | | Public HTTP or HTTPS URL of the key file |
| `key_type` | No | `pgp` | Key format: `pgp` or `ssh` |
| `readme` | No | `README.md` | Path to the README file |
| `start_marker` | No | `<!-- PUBLIC-KEY:START -->` | Beginning marker |
| `end_marker` | No | `<!-- PUBLIC-KEY:END -->` | Ending marker |

### Supported formats

**PGP**

Provide ASCII-armored public keys, such as:

```text
-----BEGIN PGP PUBLIC KEY BLOCK-----
...
-----END PGP PUBLIC KEY BLOCK-----
```

The action validates the downloaded data with GnuPG without importing it into the runner's keyring.

**SSH**

Provide one or more OpenSSH public-key entries, such as:

```text
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA... user@host
ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ... another-key
```

Blank lines and comment lines beginning with `#` are allowed. Each key entry is validated with `ssh-keygen`.

## Validation and limits

The action fails when:

- The URL is invalid, inaccessible, or redirects to a non-HTTP(S) URL.
- The download exceeds 5 MiB or takes longer than 30 seconds.
- The content does not match the selected key format.
- Private-key material is detected.
- GnuPG or `ssh-keygen` cannot validate the key.
- The README does not exist or is not valid UTF-8.
- Either marker is missing, duplicated, or incorrectly ordered.

The action uses Python's standard library for downloading and file updates. The runner must also have GnuPG installed for PGP validation or OpenSSH `ssh-keygen` for SSH validation. GitHub-hosted Ubuntu runners include these tools.

## Permissions

The action only modifies the checked-out README. It does not commit or push changes itself.

If your workflow commits the update, grant the workflow `contents: write` permission and add your own commit step.

## Security

This action is intended only for public keys. Never provide a private-key URL.

Use trusted key URLs. The action downloads their contents and publishes them in your README. PGP keys are parsed by GnuPG without being imported into the runner's keyring. SSH keys are checked with `ssh-keygen`.

## License
MIT. See [LICENSE](LICENSE).
