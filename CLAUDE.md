# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

MXroute Manager is a Python CLI tool that automates MXroute email hosting management and Cloudflare DNS record setup. It integrates two services: MXroute (via its REST API at api.mxroute.com) for domain and email account management, and Cloudflare for DNS record creation and verification.

## Setup & Commands

```bash
# Create and activate virtual environment (required on Ubuntu)
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run the CLI
python mxroute_manager.py <command>

# Test API connections (MXroute + Cloudflare)
python mxroute_manager.py test
```

There is no test suite, linter, or build system configured.

## Architecture

The app has three modules with clear separation:

- **`mxroute_manager.py`** — Main CLI entry point using Click. Defines all command groups (`domain`, `email`, `dns`) and orchestration logic. All configuration comes from `.env` environment variables.

- **`lib/mxroute_api.py`** — `MXrouteAPI` class wrapping the MXroute REST API (`https://api.mxroute.com`). Authenticates via `X-Server`, `X-Username`, and `X-API-Key` headers. Handles domain CRUD, email account CRUD, and DNS/DKIM info retrieval. Rate limited: 100 reads/min, 20 writes/min.

- **`lib/cloudflare_dns.py`** — `CloudflareDNS` class wrapping the official Cloudflare Python SDK (v3+). Manages DNS records with idempotent `ensure_record()` operations (create/update/unchanged). `setup_mxroute_dns()` and `verify_mxroute_dns()` accept a `dns_info` dict from the MXroute API to create/verify the correct records.

- **`lib/bitwarden.py`** — `BitwardenClient` class wrapping the Bitwarden CLI (`bw`) via subprocess. Handles password generation, vault unlock/lock, and CRUD for login items. Used by `email add --bw` and `email passwd --bw` to auto-generate and store passwords. No pip dependencies — requires `bw` CLI installed and logged in.

## Key Design Patterns

- **DNS info from MXroute API**: The `GET /domains/{domain}/dns` endpoint returns the exact MX hostnames, priorities, SPF value, DKIM record, and verification record. This is passed directly to Cloudflare setup/verify methods — no hardcoded DNS values.

- **Idempotent DNS operations**: `CloudflareDNS.ensure_record()` checks existing records before creating/updating, making commands safe to re-run. Action indicators: `+` created, `~` updated, `=` unchanged, `!` skipped.

- **Domain add workflow**: Adding a domain triggers a chain — add to MXroute → fetch DNS info from MXroute API → setup all Cloudflare DNS records (MX, SPF, DMARC, DKIM, verification).

- **Bitwarden credential resolution**: When `USE_BW=true` in `.env`, the CLI group callback calls `_resolve_bw_credentials()` before any subcommand runs. It unlocks the vault, fetches entries named in `CLOUDFLARE_BW_ENTRY` and `MXROUTE_BW_ENTRY`, injects their `login.password`/`login.username` into `os.environ`, then locks the vault. Existing API client constructors read from `os.environ` unchanged. Help and `init` work without BW since the callback only runs when `USE_BW` is set.

## Configuration

Requires `.env` with `CLOUDFLARE_API_TOKEN`, `MXROUTE_SERVER`, `MXROUTE_USERNAME`, `MXROUTE_API_KEY`. See `.env.example` for the template. The `init` command scaffolds the `.env` file. API keys are created at `panel.mxroute.com/api-keys.php`.
