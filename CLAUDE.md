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
python mxroute_manager.py [--config config.yaml] <command>

# Test API connections (MXroute + Cloudflare)
python mxroute_manager.py test
```

There is no test suite, linter, or build system configured.

## Architecture

The app has three modules with clear separation:

- **`mxroute_manager.py`** — Main CLI entry point using Click. Defines all command groups (`domain`, `email`, `dns`) and orchestration logic. Loads config from `.env` (credentials) and `config.yaml` (server name, defaults, predefined domains).

- **`lib/mxroute_api.py`** — `MXrouteAPI` class wrapping the MXroute REST API (`https://api.mxroute.com`). Authenticates via `X-Server`, `X-Username`, and `X-API-Key` headers. Handles domain CRUD, email account CRUD, and DNS/DKIM info retrieval. Rate limited: 100 reads/min, 20 writes/min.

- **`lib/cloudflare_dns.py`** — `CloudflareDNS` class wrapping the official Cloudflare Python SDK (v3+). Manages DNS records with idempotent `ensure_record()` operations (create/update/unchanged). Contains MXroute-specific logic for setting up MX, SPF, DMARC, and DKIM records and verifying them.

## Key Design Patterns

- **Idempotent DNS operations**: `CloudflareDNS.ensure_record()` checks existing records before creating/updating, making commands safe to re-run. Action indicators: `+` created, `~` updated, `=` unchanged, `!` skipped.

- **Domain add workflow**: Adding a domain triggers a chain — add to MXroute → fetch DKIM key from DNS info → setup all Cloudflare DNS records (MX primary/secondary, SPF, DMARC, DKIM).

- **MXroute DNS convention**: MX records use `{server_name}.mxrouting.net` (priority 10) and `{server_name}-relay.mxrouting.net` (priority 20). DKIM uses `x._domainkey.{domain}` as the record name.

## Configuration

Requires `.env` with `CLOUDFLARE_API_TOKEN`, `MXROUTE_SERVER`, `MXROUTE_USERNAME`, `MXROUTE_API_KEY`. See `.env.example` and `config.yaml.example` for templates. The `init` command scaffolds these files. API keys are created at `panel.mxroute.com/api-keys.php`.
