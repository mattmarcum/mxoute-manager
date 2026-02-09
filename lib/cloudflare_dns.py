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

    @staticmethod
    def _qualify_name(name: str, domain: str) -> str:
        """Ensure a record name is fully qualified with the domain.

        Cloudflare's API requires fully qualified names for lookups but
        auto-appends the zone domain on creation, causing mismatches if
        the MXroute API returns unqualified names like 'x._domainkey'.
        """
        if name in ("@", ""):
            return domain
        if not name.endswith(f".{domain}") and name != domain:
            return f"{name}.{domain}"
        return name

    def setup_mxroute_dns(self, domain: str, dns_info: dict) -> dict:
        """Set up all required DNS records for MXroute.

        Uses DNS info retrieved from the MXroute API to create the correct
        records in Cloudflare.

        Args:
            domain: Domain name
            dns_info: DNS configuration from MXrouteAPI.get_dns_info(),
                      containing mx_records, spf, dkim, and verification fields.

        Returns:
            Dict with results for each record type
        """
        zone_id = self.get_zone_id(domain)
        if not zone_id:
            raise ValueError(f"Domain {domain} not found in Cloudflare account")

        results = {}
        data = dns_info.get("data", dns_info)

        # MX Records
        mx_records = data.get("mx_records", [])
        for i, mx in enumerate(mx_records):
            hostname = mx.get("hostname", "")
            priority = mx.get("priority", 10)
            label = f"mx_{i}" if i > 0 else "mx_primary"
            if i == 1:
                label = "mx_secondary"

            record, action = self.ensure_record(
                zone_id=zone_id,
                record_type="MX",
                name=domain,
                content=hostname,
                priority=priority,
            )
            results[label] = {"record": hostname, "action": action}

        # SPF Record
        spf = data.get("spf")
        if spf:
            spf_value = spf.get("value", "")
            spf_name = self._qualify_name(spf.get("name", domain), domain)
            record, action = self.ensure_record(
                zone_id=zone_id,
                record_type="TXT",
                name=spf_name,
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

        # DKIM Record
        dkim = data.get("dkim")
        if dkim and dkim.get("value"):
            dkim_name = self._qualify_name(
                dkim.get("name", f"x._domainkey.{domain}"), domain
            )
            dkim_value = dkim.get("value")
            record, action = self.ensure_record(
                zone_id=zone_id,
                record_type="TXT",
                name=dkim_name,
                content=dkim_value,
            )
            results["dkim"] = {"record": dkim_name, "action": action}
        else:
            results["dkim"] = {
                "record": None,
                "action": "skipped",
                "note": "DKIM not yet available from MXroute",
            }

        # Verification Record
        verification = data.get("verification")
        if verification and verification.get("value"):
            ver_name = self._qualify_name(verification.get("name", domain), domain)
            ver_value = verification.get("value")
            record, action = self.ensure_record(
                zone_id=zone_id,
                record_type="TXT",
                name=ver_name,
                content=ver_value,
            )
            results["verification"] = {"record": ver_name, "action": action}

        return results

    def verify_mxroute_dns(self, domain: str, dns_info: dict) -> dict:
        """Verify DNS records are correctly configured for MXroute.

        Uses DNS info from the MXroute API to check that Cloudflare has
        the correct records.

        Args:
            domain: Domain name
            dns_info: DNS configuration from MXrouteAPI.get_dns_info()

        Returns:
            Dict with verification status for each record type
        """
        zone_id = self.get_zone_id(domain)
        if not zone_id:
            return {"error": f"Domain {domain} not found in Cloudflare account"}

        results = {}
        data = dns_info.get("data", dns_info)

        # Check MX Records
        mx_records_expected = data.get("mx_records", [])
        mx_records_actual = self.list_dns_records(zone_id, record_type="MX", name=domain)
        mx_contents = {r.content: r.priority for r in mx_records_actual}

        for i, mx in enumerate(mx_records_expected):
            hostname = mx.get("hostname", "")
            priority = mx.get("priority", 10)
            label = f"mx_{i}" if i > 0 else "mx_primary"
            if i == 1:
                label = "mx_secondary"

            results[label] = {
                "expected": f"{hostname} (priority {priority})",
                "found": hostname in mx_contents,
                "correct_priority": mx_contents.get(hostname) == priority,
            }

        # Check SPF
        spf = data.get("spf")
        if spf:
            spf_value = spf.get("value", "")
            txt_records = self.list_dns_records(zone_id, record_type="TXT", name=domain)
            spf_found = any(
                "v=spf1" in r.content and "mxroute.com" in r.content
                for r in txt_records
            )
            results["spf"] = {
                "expected": spf_value,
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
        dkim = data.get("dkim")
        if dkim:
            dkim_name = self._qualify_name(
                dkim.get("name", f"x._domainkey.{domain}"), domain
            )
            dkim_records = self.list_dns_records(
                zone_id, record_type="TXT", name=dkim_name
            )
            dkim_found = len(dkim_records) > 0
            results["dkim"] = {
                "expected": f"DKIM key at {dkim_name}",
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
