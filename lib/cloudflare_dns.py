"""Cloudflare DNS management using the official cloudflare Python SDK."""

import os
from typing import Optional

import cloudflare
from cloudflare import Cloudflare


class CloudflareDNS:
    """Manage DNS records via Cloudflare API."""

    def __init__(self, api_token: Optional[str] = None):
        """Initialize Cloudflare client.

        Args:
            api_token: Cloudflare API token. If not provided, reads from
                       CLOUDFLARE_API_TOKEN environment variable.
        """
        token = api_token or os.environ.get("CLOUDFLARE_API_TOKEN")
        if not token:
            raise ValueError(
                "Cloudflare API token required. Set CLOUDFLARE_API_TOKEN "
                "environment variable or pass api_token parameter."
            )
        self.client = Cloudflare(api_token=token)

    def get_zone_id(self, domain: str) -> Optional[str]:
        """Get the Cloudflare zone ID for a domain.

        Args:
            domain: Domain name (e.g., example.com)

        Returns:
            Zone ID string or None if not found
        """
        zones = self.client.zones.list(name=domain)
        for zone in zones:
            if zone.name == domain:
                return zone.id
        return None

    def list_dns_records(
        self, zone_id: str, record_type: Optional[str] = None, name: Optional[str] = None
    ) -> list:
        """List DNS records for a zone.

        Args:
            zone_id: Cloudflare zone ID
            record_type: Filter by record type (A, MX, TXT, etc.)
            name: Filter by record name

        Returns:
            List of DNS record objects
        """
        params = {}
        if record_type:
            params["type"] = record_type
        if name:
            params["name"] = name

        records = list(self.client.dns.records.list(zone_id=zone_id, **params))
        return records

    def create_dns_record(
        self,
        zone_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        priority: Optional[int] = None,
        proxied: bool = False,
    ) -> dict:
        """Create a DNS record.

        Args:
            zone_id: Cloudflare zone ID
            record_type: Record type (A, MX, TXT, CNAME, etc.)
            name: Record name (e.g., @ for root, mail, etc.)
            content: Record content/value
            ttl: Time to live (1 = automatic)
            priority: Priority for MX records
            proxied: Whether to proxy through Cloudflare (not for MX/TXT)

        Returns:
            Created record data
        """
        params = {
            "zone_id": zone_id,
            "type": record_type,
            "name": name,
            "content": content,
            "ttl": ttl,
        }
        if priority is not None:
            params["priority"] = priority
        if record_type in ("A", "AAAA", "CNAME"):
            params["proxied"] = proxied

        record = self.client.dns.records.create(**params)
        return record

    def update_dns_record(
        self,
        zone_id: str,
        record_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        priority: Optional[int] = None,
        proxied: bool = False,
    ) -> dict:
        """Update an existing DNS record.

        Args:
            zone_id: Cloudflare zone ID
            record_id: DNS record ID to update
            record_type: Record type
            name: Record name
            content: Record content/value
            ttl: Time to live
            priority: Priority for MX records
            proxied: Whether to proxy through Cloudflare

        Returns:
            Updated record data
        """
        params = {
            "zone_id": zone_id,
            "dns_record_id": record_id,
            "type": record_type,
            "name": name,
            "content": content,
            "ttl": ttl,
        }
        if priority is not None:
            params["priority"] = priority
        if record_type in ("A", "AAAA", "CNAME"):
            params["proxied"] = proxied

        record = self.client.dns.records.update(**params)
        return record

    def delete_dns_record(self, zone_id: str, record_id: str) -> bool:
        """Delete a DNS record.

        Args:
            zone_id: Cloudflare zone ID
            record_id: DNS record ID to delete

        Returns:
            True if deleted successfully
        """
        self.client.dns.records.delete(zone_id=zone_id, dns_record_id=record_id)
        return True

    def ensure_record(
        self,
        zone_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        priority: Optional[int] = None,
        proxied: bool = False,
    ) -> tuple[dict, str]:
        """Ensure a DNS record exists with the specified values.

        Creates the record if it doesn't exist, updates if it exists with
        different values, or returns existing if already correct.

        Args:
            zone_id: Cloudflare zone ID
            record_type: Record type
            name: Record name
            content: Record content/value
            ttl: Time to live
            priority: Priority for MX records
            proxied: Whether to proxy through Cloudflare

        Returns:
            Tuple of (record data, action taken: 'created', 'updated', 'unchanged')
        """
        existing = self.list_dns_records(zone_id, record_type=record_type, name=name)

        # For MX records, also check priority
        for record in existing:
            content_match = record.content == content
            priority_match = (
                priority is None or getattr(record, "priority", None) == priority
            )

            if content_match and priority_match:
                return record, "unchanged"

            # Record exists but with different content - update it
            if record_type != "MX" or getattr(record, "priority", None) == priority:
                updated = self.update_dns_record(
                    zone_id=zone_id,
                    record_id=record.id,
                    record_type=record_type,
                    name=name,
                    content=content,
                    ttl=ttl,
                    priority=priority,
                    proxied=proxied,
                )
                return updated, "updated"

        # Record doesn't exist - create it
        created = self.create_dns_record(
            zone_id=zone_id,
            record_type=record_type,
            name=name,
            content=content,
            ttl=ttl,
            priority=priority,
            proxied=proxied,
        )
        return created, "created"

    def setup_mxroute_dns(
        self, domain: str, server_name: str, dkim_key: Optional[str] = None
    ) -> dict:
        """Set up all required DNS records for MXroute.

        Args:
            domain: Domain name
            server_name: MXroute server name (e.g., 'echo')
            dkim_key: DKIM public key (optional, can be added later)

        Returns:
            Dict with results for each record type
        """
        zone_id = self.get_zone_id(domain)
        if not zone_id:
            raise ValueError(f"Domain {domain} not found in Cloudflare account")

        results = {}

        # MX Records
        mx_primary = f"{server_name}.mxrouting.net"
        mx_secondary = f"{server_name}-relay.mxrouting.net"

        record, action = self.ensure_record(
            zone_id=zone_id,
            record_type="MX",
            name=domain,
            content=mx_primary,
            priority=10,
        )
        results["mx_primary"] = {"record": mx_primary, "action": action}

        record, action = self.ensure_record(
            zone_id=zone_id,
            record_type="MX",
            name=domain,
            content=mx_secondary,
            priority=20,
        )
        results["mx_secondary"] = {"record": mx_secondary, "action": action}

        # SPF Record
        spf_value = "v=spf1 include:mxroute.com -all"
        record, action = self.ensure_record(
            zone_id=zone_id,
            record_type="TXT",
            name=domain,
            content=spf_value,
        )
        results["spf"] = {"record": spf_value, "action": action}

        # DMARC Record
        dmarc_value = "v=DMARC1; p=none"
        record, action = self.ensure_record(
            zone_id=zone_id,
            record_type="TXT",
            name=f"_dmarc.{domain}",
            content=dmarc_value,
        )
        results["dmarc"] = {"record": dmarc_value, "action": action}

        # DKIM Record (if provided)
        if dkim_key:
            record, action = self.ensure_record(
                zone_id=zone_id,
                record_type="TXT",
                name=f"x._domainkey.{domain}",
                content=dkim_key,
            )
            results["dkim"] = {"record": "x._domainkey", "action": action}
        else:
            results["dkim"] = {
                "record": None,
                "action": "skipped",
                "note": "Retrieve DKIM key from DirectAdmin and run again",
            }

        return results

    def verify_mxroute_dns(self, domain: str, server_name: str) -> dict:
        """Verify DNS records are correctly configured for MXroute.

        Args:
            domain: Domain name
            server_name: MXroute server name

        Returns:
            Dict with verification status for each record type
        """
        zone_id = self.get_zone_id(domain)
        if not zone_id:
            return {"error": f"Domain {domain} not found in Cloudflare account"}

        results = {}

        # Check MX Records
        mx_records = self.list_dns_records(zone_id, record_type="MX", name=domain)
        mx_contents = {r.content: r.priority for r in mx_records}

        expected_primary = f"{server_name}.mxrouting.net"
        expected_secondary = f"{server_name}-relay.mxrouting.net"

        results["mx_primary"] = {
            "expected": f"{expected_primary} (priority 10)",
            "found": expected_primary in mx_contents,
            "correct_priority": mx_contents.get(expected_primary) == 10,
        }
        results["mx_secondary"] = {
            "expected": f"{expected_secondary} (priority 20)",
            "found": expected_secondary in mx_contents,
            "correct_priority": mx_contents.get(expected_secondary) == 20,
        }

        # Check SPF
        txt_records = self.list_dns_records(zone_id, record_type="TXT", name=domain)
        spf_found = any("v=spf1" in r.content and "mxroute.com" in r.content for r in txt_records)
        results["spf"] = {
            "expected": "v=spf1 include:mxroute.com -all",
            "found": spf_found,
        }

        # Check DMARC
        dmarc_records = self.list_dns_records(
            zone_id, record_type="TXT", name=f"_dmarc.{domain}"
        )
        dmarc_found = any("v=DMARC1" in r.content for r in dmarc_records)
        results["dmarc"] = {
            "expected": "v=DMARC1; p=none (or stricter)",
            "found": dmarc_found,
        }

        # Check DKIM
        dkim_records = self.list_dns_records(
            zone_id, record_type="TXT", name=f"x._domainkey.{domain}"
        )
        dkim_found = len(dkim_records) > 0
        results["dkim"] = {
            "expected": "DKIM key at x._domainkey",
            "found": dkim_found,
        }

        # Overall status
        all_found = all(
            r.get("found", False)
            for r in results.values()
            if isinstance(r, dict) and "found" in r
        )
        results["status"] = "OK" if all_found else "INCOMPLETE"

        return results
