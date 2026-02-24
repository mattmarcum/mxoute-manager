#!/usr/bin/env python3
"""MXroute Manager - CLI tool for managing MXroute email and Cloudflare DNS.

This tool integrates MXroute with Cloudflare to automate:
- Adding domains to MXroute
- Creating email accounts
- Setting up DNS records (MX, SPF, DKIM, DMARC)
- Verifying DNS configuration
"""

import os
import sys
import time
from pathlib import Path

import click
from dotenv import load_dotenv

from lib import CloudflareDNS, MXrouteAPI
from lib.bitwarden import BitwardenClient, BitwardenError
from lib.mxroute_api import MXrouteAPIError

# Load environment variables from .env file
load_dotenv()


def _echo_api_error(e: MXrouteAPIError, prefix: str = "MXroute Error"):
    """Print an API error, with verbose details if -v/VERBOSE=1 is set."""
    click.echo(f"{prefix}: {e.message}", err=True)
    verbose = os.environ.get("VERBOSE", "").lower() in ("1", "true", "yes")
    if verbose and e.response is not None:
        click.echo(f"  HTTP {e.response.status_code} | code: {e.code}", err=True)
        click.echo(f"  URL: {e.response.request.method} {e.response.url}", err=True)
        body = e.response.text[:500]
        click.echo(f"  Response: {body}", err=True)
    elif not verbose and e.response is not None:
        click.echo("  (set VERBOSE=1 for full response details)", err=True)


def _resolve_bw_credentials():
    """Pull API credentials from Bitwarden vault when USE_BW is set."""
    cf_entry = os.environ.get("CLOUDFLARE_BW_ENTRY")
    mx_entry = os.environ.get("MXROUTE_BW_ENTRY")

    if not cf_entry and not mx_entry:
        return

    bw = BitwardenClient()
    bw.unlock()

    try:
        # Single CLI call to fetch all needed entries
        names = [n for n in [cf_entry, mx_entry] if n]
        items = bw.get_items(names)

        if cf_entry:
            item = items.get(cf_entry)
            if item and item.get("login", {}).get("password"):
                os.environ["CLOUDFLARE_API_TOKEN"] = item["login"]["password"]
            else:
                raise BitwardenError(f"Bitwarden entry '{cf_entry}' not found or has no password")

        if mx_entry:
            item = items.get(mx_entry)
            if not item:
                raise BitwardenError(f"Bitwarden entry '{mx_entry}' not found")
            login = item.get("login")
            if not login:
                item_type = item.get("type", "unknown")
                raise BitwardenError(
                    f"Bitwarden entry '{mx_entry}' has no login data (item type={item_type})"
                )
            if login.get("username"):
                os.environ["MXROUTE_USERNAME"] = login["username"]
            if login.get("password"):
                os.environ["MXROUTE_API_KEY"] = login["password"]

        click.echo("Loaded credentials from Bitwarden.")
    finally:
        bw.lock()


@click.group()
def cli():
    """MXroute Manager - Manage email accounts and DNS records."""
    if os.environ.get("USE_BW", "").lower() in ("true", "1", "yes"):
        _resolve_bw_credentials()


# =============================================================================
# Domain Commands
# =============================================================================


@cli.group()
def domain():
    """Manage domains."""
    pass


@domain.command("list")
def domain_list():
    """List all domains in MXroute."""
    try:
        api = MXrouteAPI()
        domains = api.list_domains()
        if domains:
            click.echo("Domains:")
            for d in domains:
                click.echo(f"  - {d}")
        else:
            click.echo("No domains found.")
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@domain.command("add")
@click.argument("domain_name")
@click.option("--setup-dns/--no-setup-dns", default=True, help="Set up Cloudflare DNS")
def domain_add(domain_name, setup_dns):
    """Add a domain to MXroute and optionally set up DNS."""
    try:
        api = MXrouteAPI()
        cf = CloudflareDNS()

        # Step 1: Add verification TXT record
        click.echo("Fetching verification key from MXroute...")
        verify_record = api.get_verification_key()
        zone_id = cf.get_zone_id(domain_name)
        if not zone_id:
            click.echo(f"Domain {domain_name} not found in Cloudflare.", err=True)
            sys.exit(1)

        click.echo(f"Adding verification TXT record: {verify_record['name']}...")
        _, action = cf.ensure_record(
            zone_id=zone_id,
            record_type="TXT",
            name=f"{verify_record['name']}.{domain_name}",
            content=verify_record["value"],
        )
        symbol = {"created": "+", "updated": "~", "unchanged": "=", "skipped": "!"}
        click.echo(f"  [{symbol.get(action, '?')}] Verification TXT ({action})")

        # Step 2: Add domain with retries for DNS propagation
        click.echo(f"\nAdding domain {domain_name} to MXroute...")
        max_retries = 6
        retry_delay = 10
        added = False

        for attempt in range(max_retries + 1):
            try:
                api.add_domain(domain_name)
                added = True
                break
            except MXrouteAPIError as e:
                if "verif" not in e.message.lower() or attempt == max_retries:
                    raise
                remaining = (max_retries - attempt) * retry_delay
                click.echo(
                    f"  Verification pending, retrying in {retry_delay}s "
                    f"({remaining}s remaining)..."
                )
                time.sleep(retry_delay)

        if not added:
            click.echo(
                f"\nVerification TXT record was added to Cloudflare but MXroute "
                f"has not seen it yet. Re-run 'domain add {domain_name}' shortly.",
                err=True,
            )
            sys.exit(1)

        click.echo(f"Domain {domain_name} added to MXroute.")

        # Step 3: Set up remaining DNS records
        if setup_dns:
            click.echo("\nFetching DNS configuration from MXroute...")
            dns_info = api.get_dns_info(domain_name)

            click.echo("Setting up Cloudflare DNS records...")
            results = cf.setup_mxroute_dns(domain_name, dns_info)

            click.echo("\nDNS Record Results:")
            for record_type, info in results.items():
                action = info.get("action", "unknown")
                record = info.get("record", "N/A")
                click.echo(f"  [{symbol.get(action, '?')}] {record_type}: {record} ({action})")

            if results.get("dkim", {}).get("action") == "skipped":
                click.echo(
                    "\nNote: DKIM was skipped. Run 'dns setup-dkim' to add it later."
                )

    except MXrouteAPIError as e:
        _echo_api_error(e)
        sys.exit(1)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@domain.command("verify")
@click.argument("domain_name")
def domain_verify(domain_name):
    """Add the verification TXT record to Cloudflare for a domain.

    Use this to pre-stage domain verification before running 'domain add'.
    """
    try:
        api = MXrouteAPI()
        cf = CloudflareDNS()

        click.echo("Fetching verification key from MXroute...")
        verify_record = api.get_verification_key()

        zone_id = cf.get_zone_id(domain_name)
        if not zone_id:
            click.echo(f"Domain {domain_name} not found in Cloudflare.", err=True)
            sys.exit(1)

        click.echo(f"Adding verification TXT record: {verify_record['name']}...")
        _, action = cf.ensure_record(
            zone_id=zone_id,
            record_type="TXT",
            name=f"{verify_record['name']}.{domain_name}",
            content=verify_record["value"],
        )
        symbol = {"created": "+", "updated": "~", "unchanged": "=", "skipped": "!"}
        click.echo(f"  [{symbol.get(action, '?')}] Verification TXT ({action})")
        click.echo(f"\nVerification record staged. Run 'domain add {domain_name}' to continue.")

    except MXrouteAPIError as e:
        _echo_api_error(e)
        sys.exit(1)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@domain.command("remove")
@click.argument("domain_name")
@click.confirmation_option(prompt="Are you sure you want to remove this domain?")
def domain_remove(domain_name):
    """Remove a domain from MXroute."""
    try:
        api = MXrouteAPI()
        click.echo(f"Removing domain {domain_name}...")
        api.delete_domain(domain_name)
        click.echo(f"Domain {domain_name} removed.")
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


# =============================================================================
# Email Commands
# =============================================================================


@cli.group()
def email():
    """Manage email accounts."""
    pass


@email.command("list")
@click.argument("domain_name")
def email_list(domain_name):
    """List email accounts for a domain."""
    try:
        api = MXrouteAPI()
        accounts = api.list_email_accounts(domain_name)
        if accounts:
            click.echo(f"Email accounts for {domain_name}:")
            for acc in accounts:
                click.echo(f"  - {acc}@{domain_name}")
        else:
            click.echo(f"No email accounts found for {domain_name}.")
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@email.command("add")
@click.argument("domain_name")
@click.argument("username")
@click.option("--password", "-p", default=None, hide_input=True)
@click.option("--quota", "-q", default=0, help="Mailbox quota in MB (0 for unlimited)")
@click.option("--bw", is_flag=True, help="Generate password and store in Bitwarden")
def email_add(domain_name, username, password, quota, bw):
    """Create an email account."""
    try:
        if not bw and password is None and os.environ.get("USE_BW", "").lower() in ("true", "1", "yes"):
            bw = True
        if bw:
            bw_client = BitwardenClient()
            password = bw_client.generate_password()
            click.echo(f"Generated password via Bitwarden CLI.")
        elif password is None:
            password = click.prompt("Password", hide_input=True, confirmation_prompt=True)

        api = MXrouteAPI()
        click.echo(f"Creating email account {username}@{domain_name}...")
        api.create_email_account(domain_name, username, password, quota)
        click.echo(f"Email account {username}@{domain_name} created.")
        if quota > 0:
            click.echo(f"Quota: {quota} MB")

        if bw:
            try:
                bw_client.unlock()
                bw_client.create_login_item(
                    name=f"{username}@{domain_name}",
                    username=f"{username}@{domain_name}",
                    password=password,
                    uri=f"https://mail.{domain_name}",
                    notes="Created by MXroute Manager",
                )
                bw_client.lock()
                click.echo(f"Password saved to Bitwarden vault.")
            except BitwardenError as e:
                click.echo(f"Warning: Failed to save to Bitwarden: {e.message}", err=True)
                click.echo(f"Password: {password}", err=True)

    except BitwardenError as e:
        click.echo(f"Bitwarden Error: {e.message}", err=True)
        sys.exit(1)
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@email.command("remove")
@click.argument("domain_name")
@click.argument("username")
@click.confirmation_option(prompt="Are you sure you want to remove this email account?")
def email_remove(domain_name, username):
    """Remove an email account."""
    try:
        api = MXrouteAPI()
        click.echo(f"Removing email account {username}@{domain_name}...")
        api.delete_email_account(domain_name, username)
        click.echo(f"Email account {username}@{domain_name} removed.")
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@email.command("passwd")
@click.argument("domain_name")
@click.argument("username")
@click.option("--password", "-p", default=None, hide_input=True)
@click.option("--bw", is_flag=True, help="Generate password and update in Bitwarden")
def email_passwd(domain_name, username, password, bw):
    """Change password for an email account."""
    try:
        if not bw and password is None and os.environ.get("USE_BW", "").lower() in ("true", "1", "yes"):
            bw = True
        if bw:
            bw_client = BitwardenClient()
            password = bw_client.generate_password()
            click.echo(f"Generated password via Bitwarden CLI.")
        elif password is None:
            password = click.prompt("Password", hide_input=True, confirmation_prompt=True)

        api = MXrouteAPI()
        api.change_email_password(domain_name, username, password)
        click.echo(f"Password changed for {username}@{domain_name}.")

        if bw:
            try:
                bw_client.unlock()
                item_name = f"{username}@{domain_name}"
                existing = bw_client.find_item(item_name)
                if existing:
                    bw_client.update_item_password(existing["id"], password)
                    click.echo(f"Password updated in Bitwarden vault.")
                else:
                    bw_client.create_login_item(
                        name=item_name,
                        username=item_name,
                        password=password,
                        uri=f"https://mail.{domain_name}",
                        notes="Created by MXroute Manager",
                    )
                    click.echo(f"Password saved to Bitwarden vault (new entry).")
                bw_client.lock()
            except BitwardenError as e:
                click.echo(f"Warning: Failed to save to Bitwarden: {e.message}", err=True)
                click.echo(f"Password: {password}", err=True)

    except BitwardenError as e:
        click.echo(f"Bitwarden Error: {e.message}", err=True)
        sys.exit(1)
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@email.command("quota")
@click.argument("domain_name")
@click.argument("username")
@click.argument("quota", type=int)
def email_quota(domain_name, username, quota):
    """Set quota for an email account (in MB, 0 for unlimited)."""
    try:
        api = MXrouteAPI()
        api.set_email_quota(domain_name, username, quota)
        quota_str = f"{quota} MB" if quota > 0 else "unlimited"
        click.echo(f"Quota set to {quota_str} for {username}@{domain_name}.")
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


# =============================================================================
# DNS Commands
# =============================================================================


@cli.group()
def dns():
    """Manage DNS records."""
    pass


@dns.command("info")
@click.argument("domain_name")
def dns_info(domain_name):
    """Show raw DNS configuration from MXroute API."""
    import json as json_mod

    try:
        api = MXrouteAPI()
        info = api.get_dns_info(domain_name)
        click.echo(json_mod.dumps(info, indent=2))
    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@dns.command("setup")
@click.argument("domain_name")
def dns_setup(domain_name):
    """Set up all required DNS records for a domain."""
    try:
        # Get required DNS records from MXroute
        api = MXrouteAPI()
        click.echo(f"Fetching DNS configuration from MXroute...")
        dns_info = api.get_dns_info(domain_name)

        # Set up Cloudflare DNS
        cf = CloudflareDNS()
        click.echo(f"Setting up DNS records for {domain_name}...")
        results = cf.setup_mxroute_dns(domain_name, dns_info)

        click.echo("\nDNS Record Results:")
        for record_type, info in results.items():
            action = info.get("action", "unknown")
            record = info.get("record", "N/A")
            symbol = {"created": "+", "updated": "~", "unchanged": "=", "skipped": "!"}
            click.echo(f"  [{symbol.get(action, '?')}] {record_type}: {record} ({action})")

    except (MXrouteAPIError, ValueError) as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@dns.command("verify")
@click.argument("domain_name")
def dns_verify(domain_name):
    """Verify DNS records are correctly configured."""
    try:
        # Get expected DNS records from MXroute
        api = MXrouteAPI()
        click.echo(f"Fetching DNS configuration from MXroute...")
        dns_info = api.get_dns_info(domain_name)

        cf = CloudflareDNS()
        click.echo(f"Verifying DNS records for {domain_name}...")
        results = cf.verify_mxroute_dns(domain_name, dns_info)

        if "error" in results:
            click.echo(f"Error: {results['error']}", err=True)
            sys.exit(1)

        click.echo("\nDNS Verification Results:")
        for record_type, info in results.items():
            if record_type == "status":
                continue
            found = info.get("found", False)
            expected = info.get("expected", "")
            symbol = "OK" if found else "MISSING"
            click.echo(f"  [{symbol}] {record_type}: {expected}")

        status = results.get("status", "UNKNOWN")
        click.echo(f"\nOverall Status: {status}")

        if status != "OK":
            click.echo("\nRun 'dns setup <domain>' to fix missing records.")
            sys.exit(1)

    except (MXrouteAPIError, ValueError) as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@dns.command("get-dkim")
@click.argument("domain_name")
def dns_get_dkim(domain_name):
    """Get DKIM key from MXroute for a domain."""
    try:
        api = MXrouteAPI()
        click.echo(f"Fetching DKIM key for {domain_name}...")
        dkim_key = api.get_dkim_key(domain_name)

        if dkim_key:
            click.echo(f"\nDKIM Key for {domain_name}:")
            click.echo(f"  Record: x._domainkey.{domain_name}")
            click.echo(f"  Type: TXT")
            click.echo(f"  Value: {dkim_key}")
        else:
            click.echo(f"No DKIM key found for {domain_name}.")

    except MXrouteAPIError as e:
        _echo_api_error(e, prefix="Error")
        sys.exit(1)


@dns.command("setup-dkim")
@click.argument("domain_name")
def dns_setup_dkim(domain_name):
    """Fetch DKIM from MXroute and add to Cloudflare."""
    try:
        # Get DKIM key from MXroute
        api = MXrouteAPI()
        click.echo(f"Fetching DKIM key for {domain_name}...")
        dkim_key = api.get_dkim_key(domain_name)

        if not dkim_key:
            click.echo("Could not retrieve DKIM key from MXroute.", err=True)
            sys.exit(1)

        # Add to Cloudflare
        cf = CloudflareDNS()
        zone_id = cf.get_zone_id(domain_name)
        if not zone_id:
            click.echo(f"Domain {domain_name} not found in Cloudflare.", err=True)
            sys.exit(1)

        record, action = cf.ensure_record(
            zone_id=zone_id,
            record_type="TXT",
            name=f"x._domainkey.{domain_name}",
            content=dkim_key,
        )
        click.echo(f"DKIM record {action}: x._domainkey.{domain_name}")

    except (MXrouteAPIError, ValueError) as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


# =============================================================================
# Utility Commands
# =============================================================================


@cli.command("test")
def test_connection():
    """Test connections to MXroute and Cloudflare."""
    click.echo("Testing connections...\n")

    # Test MXroute
    click.echo("MXroute:")
    try:
        api = MXrouteAPI()
        if api.test_connection():
            click.echo("  [OK] Connected successfully")
            domains = api.list_domains()
            click.echo(f"  [OK] Found {len(domains)} domain(s)")
        else:
            click.echo("  [FAIL] Connection failed")
    except (MXrouteAPIError, ValueError) as e:
        click.echo(f"  [FAIL] {e}")

    # Test Cloudflare
    click.echo("\nCloudflare:")
    try:
        cf = CloudflareDNS()
        # Try to list zones
        zones = list(cf.client.zones.list())
        click.echo("  [OK] Connected successfully")
        click.echo(f"  [OK] Found {len(zones)} zone(s)")
    except Exception as e:
        click.echo(f"  [FAIL] {e}")


@cli.command("init")
def init_config():
    """Initialize configuration files."""
    env_file = Path(".env")
    if not env_file.exists():
        example = Path(".env.example")
        if example.exists():
            env_file.write_text(example.read_text())
            env_file.chmod(0o600)
            click.echo("Created .env from .env.example (permissions: 600)")
            click.echo("Please edit .env with your credentials.")
        else:
            click.echo(".env.example not found", err=True)
    else:
        click.echo(".env already exists")


if __name__ == "__main__":
    cli()
