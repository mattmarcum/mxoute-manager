#!/usr/bin/env python3
"""MXroute Manager - CLI tool for managing MXroute email and Cloudflare DNS.

This tool integrates MXroute (DirectAdmin) with Cloudflare to automate:
- Adding domains to MXroute
- Creating email accounts
- Setting up DNS records (MX, SPF, DKIM, DMARC)
- Verifying DNS configuration
"""

import os
import sys
from pathlib import Path

import click
import yaml
from dotenv import load_dotenv

from lib import CloudflareDNS, DirectAdminAPI
from lib.directadmin_api import DirectAdminAPIError

# Load environment variables from .env file
load_dotenv()


def load_config(config_path: str = "config.yaml") -> dict:
    """Load configuration from YAML file."""
    path = Path(config_path)
    if not path.exists():
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def get_server_name(config: dict) -> str:
    """Get MXroute server name from config or prompt."""
    server = config.get("mxroute", {}).get("server")
    if not server:
        server = click.prompt("MXroute server name (e.g., 'echo')")
    return server


@click.group()
@click.option(
    "--config",
    "-c",
    default="config.yaml",
    help="Path to config file",
    type=click.Path(),
)
@click.pass_context
def cli(ctx, config):
    """MXroute Manager - Manage email accounts and DNS records."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config)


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
        da = DirectAdminAPI()
        domains = da.list_domains()
        if domains:
            click.echo("Domains:")
            for d in domains:
                click.echo(f"  - {d}")
        else:
            click.echo("No domains found.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@domain.command("add")
@click.argument("domain_name")
@click.option("--setup-dns/--no-setup-dns", default=True, help="Set up Cloudflare DNS")
@click.pass_context
def domain_add(ctx, domain_name, setup_dns):
    """Add a domain to MXroute and optionally set up DNS."""
    config = ctx.obj["config"]
    server = get_server_name(config)

    try:
        # Add domain to DirectAdmin
        da = DirectAdminAPI()
        click.echo(f"Adding domain {domain_name} to MXroute...")
        result = da.add_domain(domain_name)

        if result.get("error") == "1":
            click.echo(f"Error: {result.get('text', 'Unknown error')}", err=True)
            sys.exit(1)

        click.echo(f"Domain {domain_name} added to MXroute.")

        # Enable DKIM
        click.echo("Enabling DKIM...")
        da.enable_dkim(domain_name)

        if setup_dns:
            # Get DKIM key
            dkim_key = da.get_dkim_key(domain_name)

            # Set up Cloudflare DNS
            click.echo("Setting up Cloudflare DNS records...")
            cf = CloudflareDNS()
            results = cf.setup_mxroute_dns(domain_name, server, dkim_key)

            click.echo("\nDNS Record Results:")
            for record_type, info in results.items():
                action = info.get("action", "unknown")
                record = info.get("record", "N/A")
                symbol = {"created": "+", "updated": "~", "unchanged": "=", "skipped": "!"}
                click.echo(f"  [{symbol.get(action, '?')}] {record_type}: {record} ({action})")

            if results.get("dkim", {}).get("action") == "skipped":
                click.echo(
                    "\nNote: DKIM was skipped. Run 'mxroute dns setup-dkim' to add it later."
                )

    except DirectAdminAPIError as e:
        click.echo(f"DirectAdmin Error: {e.message}", err=True)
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
        da = DirectAdminAPI()
        click.echo(f"Removing domain {domain_name}...")
        da.delete_domain(domain_name)
        click.echo(f"Domain {domain_name} removed.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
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
        da = DirectAdminAPI()
        accounts = da.list_email_accounts(domain_name)
        if accounts:
            click.echo(f"Email accounts for {domain_name}:")
            for acc in accounts:
                click.echo(f"  - {acc}@{domain_name}")
        else:
            click.echo(f"No email accounts found for {domain_name}.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@email.command("add")
@click.argument("domain_name")
@click.argument("username")
@click.option("--password", "-p", prompt=True, hide_input=True, confirmation_prompt=True)
@click.option("--quota", "-q", default=0, help="Mailbox quota in MB (0 for unlimited)")
def email_add(domain_name, username, password, quota):
    """Create an email account."""
    try:
        da = DirectAdminAPI()
        click.echo(f"Creating email account {username}@{domain_name}...")
        result = da.create_email_account(domain_name, username, password, quota)

        if result.get("error") == "1":
            click.echo(f"Error: {result.get('text', 'Unknown error')}", err=True)
            sys.exit(1)

        click.echo(f"Email account {username}@{domain_name} created.")
        if quota > 0:
            click.echo(f"Quota: {quota} MB")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@email.command("remove")
@click.argument("domain_name")
@click.argument("username")
@click.confirmation_option(prompt="Are you sure you want to remove this email account?")
def email_remove(domain_name, username):
    """Remove an email account."""
    try:
        da = DirectAdminAPI()
        click.echo(f"Removing email account {username}@{domain_name}...")
        da.delete_email_account(domain_name, username)
        click.echo(f"Email account {username}@{domain_name} removed.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@email.command("passwd")
@click.argument("domain_name")
@click.argument("username")
@click.option("--password", "-p", prompt=True, hide_input=True, confirmation_prompt=True)
def email_passwd(domain_name, username, password):
    """Change password for an email account."""
    try:
        da = DirectAdminAPI()
        da.change_email_password(domain_name, username, password)
        click.echo(f"Password changed for {username}@{domain_name}.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@email.command("quota")
@click.argument("domain_name")
@click.argument("username")
@click.argument("quota", type=int)
def email_quota(domain_name, username, quota):
    """Set quota for an email account (in MB, 0 for unlimited)."""
    try:
        da = DirectAdminAPI()
        da.set_email_quota(domain_name, username, quota)
        quota_str = f"{quota} MB" if quota > 0 else "unlimited"
        click.echo(f"Quota set to {quota_str} for {username}@{domain_name}.")
    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


# =============================================================================
# DNS Commands
# =============================================================================


@cli.group()
def dns():
    """Manage DNS records."""
    pass


@dns.command("setup")
@click.argument("domain_name")
@click.pass_context
def dns_setup(ctx, domain_name):
    """Set up all required DNS records for a domain."""
    config = ctx.obj["config"]
    server = get_server_name(config)

    try:
        # Try to get DKIM key from DirectAdmin
        da = DirectAdminAPI()
        dkim_key = da.get_dkim_key(domain_name)

        # Set up Cloudflare DNS
        cf = CloudflareDNS()
        click.echo(f"Setting up DNS records for {domain_name}...")
        results = cf.setup_mxroute_dns(domain_name, server, dkim_key)

        click.echo("\nDNS Record Results:")
        for record_type, info in results.items():
            action = info.get("action", "unknown")
            record = info.get("record", "N/A")
            symbol = {"created": "+", "updated": "~", "unchanged": "=", "skipped": "!"}
            click.echo(f"  [{symbol.get(action, '?')}] {record_type}: {record} ({action})")

    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@dns.command("verify")
@click.argument("domain_name")
@click.pass_context
def dns_verify(ctx, domain_name):
    """Verify DNS records are correctly configured."""
    config = ctx.obj["config"]
    server = get_server_name(config)

    try:
        cf = CloudflareDNS()
        click.echo(f"Verifying DNS records for {domain_name}...")
        results = cf.verify_mxroute_dns(domain_name, server)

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
            click.echo("\nRun 'mxroute dns setup <domain>' to fix missing records.")
            sys.exit(1)

    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


@dns.command("get-dkim")
@click.argument("domain_name")
def dns_get_dkim(domain_name):
    """Get DKIM key from DirectAdmin for a domain."""
    try:
        da = DirectAdminAPI()
        click.echo(f"Fetching DKIM key for {domain_name}...")
        dkim_key = da.get_dkim_key(domain_name)

        if dkim_key:
            click.echo(f"\nDKIM Key for {domain_name}:")
            click.echo(f"  Record: x._domainkey.{domain_name}")
            click.echo(f"  Type: TXT")
            click.echo(f"  Value: {dkim_key}")
        else:
            click.echo(f"No DKIM key found for {domain_name}.")
            click.echo("Try enabling DKIM first with: mxroute dns enable-dkim <domain>")

    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@dns.command("enable-dkim")
@click.argument("domain_name")
def dns_enable_dkim(domain_name):
    """Enable DKIM for a domain in DirectAdmin."""
    try:
        da = DirectAdminAPI()
        click.echo(f"Enabling DKIM for {domain_name}...")
        da.enable_dkim(domain_name)
        click.echo("DKIM enabled.")

        # Get and display the key
        dkim_key = da.get_dkim_key(domain_name)
        if dkim_key:
            click.echo(f"\nDKIM Key:")
            click.echo(f"  Record: x._domainkey.{domain_name}")
            click.echo(f"  Value: {dkim_key}")

    except DirectAdminAPIError as e:
        click.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@dns.command("setup-dkim")
@click.argument("domain_name")
def dns_setup_dkim(domain_name):
    """Fetch DKIM from DirectAdmin and add to Cloudflare."""
    try:
        # Get DKIM key from DirectAdmin
        da = DirectAdminAPI()
        click.echo(f"Fetching DKIM key for {domain_name}...")
        dkim_key = da.get_dkim_key(domain_name)

        if not dkim_key:
            click.echo("No DKIM key found. Enabling DKIM...")
            da.enable_dkim(domain_name)
            dkim_key = da.get_dkim_key(domain_name)

        if not dkim_key:
            click.echo("Could not retrieve DKIM key.", err=True)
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

    except (DirectAdminAPIError, ValueError) as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)


# =============================================================================
# Utility Commands
# =============================================================================


@cli.command("test")
def test_connection():
    """Test connections to DirectAdmin and Cloudflare."""
    click.echo("Testing connections...\n")

    # Test DirectAdmin
    click.echo("DirectAdmin:")
    try:
        da = DirectAdminAPI()
        if da.test_connection():
            click.echo("  [OK] Connected successfully")
            domains = da.list_domains()
            click.echo(f"  [OK] Found {len(domains)} domain(s)")
        else:
            click.echo("  [FAIL] Connection failed")
    except (DirectAdminAPIError, ValueError) as e:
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
    # Create .env if it doesn't exist
    env_file = Path(".env")
    if not env_file.exists():
        example = Path(".env.example")
        if example.exists():
            env_file.write_text(example.read_text())
            click.echo("Created .env from .env.example")
            click.echo("Please edit .env with your credentials.")
        else:
            click.echo(".env.example not found", err=True)
    else:
        click.echo(".env already exists")

    # Create config.yaml if it doesn't exist
    config_file = Path("config.yaml")
    if not config_file.exists():
        example = Path("config.yaml.example")
        if example.exists():
            config_file.write_text(example.read_text())
            click.echo("Created config.yaml from config.yaml.example")
            click.echo("Please edit config.yaml with your settings.")
        else:
            click.echo("config.yaml.example not found", err=True)
    else:
        click.echo("config.yaml already exists")


if __name__ == "__main__":
    cli()
