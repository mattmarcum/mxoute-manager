"""MXroute API client for email and domain management.

Uses the MXroute REST API at https://api.mxroute.com
Authentication requires: server hostname, username, and API key.
API keys can be created at panel.mxroute.com/api-keys.php
"""

import os
from typing import Optional

import requests

BASE_URL = "https://api.mxroute.com"


class MXrouteAPIError(Exception):
    """Exception raised for MXroute API errors."""

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        response: Optional[requests.Response] = None,
    ):
        self.message = message
        self.code = code
        self.response = response
        super().__init__(self.message)


class MXrouteAPI:
    """MXroute API client for email and domain management."""

    def __init__(
        self,
        server: Optional[str] = None,
        username: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        """Initialize MXroute API client.

        Args:
            server: Mail server hostname (e.g., eagle.mxlogin.com)
            username: MXroute/DirectAdmin username
            api_key: API key from panel.mxroute.com/api-keys.php

        Environment variables used if parameters not provided:
            MXROUTE_SERVER, MXROUTE_USERNAME, MXROUTE_API_KEY
        """
        self.server = server or os.environ.get("MXROUTE_SERVER", "")
        self.username = username or os.environ.get("MXROUTE_USERNAME", "")
        self.api_key = api_key or os.environ.get("MXROUTE_API_KEY", "")

        if not self.server:
            raise ValueError(
                "MXroute server required. Set MXROUTE_SERVER environment variable."
            )
        if not self.username:
            raise ValueError(
                "MXroute username required. Set MXROUTE_USERNAME environment variable."
            )
        if not self.api_key:
            raise ValueError(
                "MXroute API key required. Set MXROUTE_API_KEY environment variable. "
                "Create one at panel.mxroute.com/api-keys.php"
            )

        self.session = requests.Session()
        self.session.headers.update(
            {
                "X-Server": self.server,
                "X-Username": self.username,
                "X-API-Key": self.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    def _request(
        self,
        method: str,
        endpoint: str,
        json: Optional[dict] = None,
    ) -> dict:
        """Make a request to the MXroute API.

        Args:
            method: HTTP method (GET, POST, PATCH, DELETE)
            endpoint: API endpoint path
            json: JSON request body

        Returns:
            Response data as dict or list
        """
        url = f"{BASE_URL}{endpoint}"

        try:
            response = self.session.request(
                method=method,
                url=url,
                json=json,
                timeout=30,
            )
        except requests.exceptions.RequestException as e:
            raise MXrouteAPIError(f"Request failed: {e}") from e

        # Handle rate limiting
        if response.status_code == 429:
            reset = response.headers.get("X-RateLimit-Reset", "unknown")
            raise MXrouteAPIError(
                f"Rate limited. Resets at {reset}",
                code="RATE_LIMITED",
                response=response,
            )

        try:
            data = response.json()
        except ValueError:
            raise MXrouteAPIError(
                f"Invalid JSON response: {response.text}",
                response=response,
            )

        # Check for API error response
        if not response.ok or (
            isinstance(data, dict) and data.get("success") is False
        ):
            error = data.get("error", {}) if isinstance(data, dict) else {}
            msg = error.get("message", response.text) if isinstance(error, dict) else str(error)
            code = error.get("code", str(response.status_code)) if isinstance(error, dict) else str(response.status_code)
            raise MXrouteAPIError(msg, code=code, response=response)

        return data

    def _get(self, endpoint: str) -> dict:
        """Make a GET request."""
        return self._request("GET", endpoint)

    def _post(self, endpoint: str, json: Optional[dict] = None) -> dict:
        """Make a POST request."""
        return self._request("POST", endpoint, json=json)

    def _patch(self, endpoint: str, json: Optional[dict] = None) -> dict:
        """Make a PATCH request."""
        return self._request("PATCH", endpoint, json=json)

    def _delete(self, endpoint: str) -> dict:
        """Make a DELETE request."""
        return self._request("DELETE", endpoint)

    # Domain Management

    def list_domains(self) -> list:
        """List all domains.

        Returns:
            List of domain names
        """
        response = self._get("/domains")
        if isinstance(response, list):
            return [
                d.get("domain", d) if isinstance(d, dict) else d for d in response
            ]
        if isinstance(response, dict) and "data" in response:
            return [
                d.get("domain", d) if isinstance(d, dict) else d
                for d in response["data"]
            ]
        return response

    def add_domain(self, domain: str) -> dict:
        """Add a domain.

        Args:
            domain: Domain name to add

        Returns:
            API response
        """
        return self._post("/domains", json={"domain": domain})

    def delete_domain(self, domain: str) -> dict:
        """Delete a domain.

        Args:
            domain: Domain name to delete

        Returns:
            API response
        """
        return self._delete(f"/domains/{domain}")

    def get_domain_info(self, domain: str) -> dict:
        """Get information about a domain.

        Args:
            domain: Domain name

        Returns:
            Domain information
        """
        return self._get(f"/domains/{domain}")

    # Email Account Management

    def list_email_accounts(self, domain: str) -> list:
        """List all email accounts for a domain.

        Args:
            domain: Domain name

        Returns:
            List of email usernames
        """
        response = self._get(f"/domains/{domain}/email-accounts")
        if isinstance(response, list):
            return [
                a.get("username", a) if isinstance(a, dict) else a for a in response
            ]
        if isinstance(response, dict) and "data" in response:
            return [
                a.get("username", a) if isinstance(a, dict) else a
                for a in response["data"]
            ]
        return response

    def create_email_account(
        self,
        domain: str,
        user: str,
        password: str,
        quota: int = 0,
    ) -> dict:
        """Create an email account.

        Args:
            domain: Domain name
            user: Email username (part before @)
            password: Account password (min 6 characters)
            quota: Mailbox quota in MB (0 for unlimited)

        Returns:
            API response
        """
        data = {"username": user, "password": password}
        if quota > 0:
            data["quota"] = quota
        return self._post(f"/domains/{domain}/email-accounts", json=data)

    def delete_email_account(self, domain: str, user: str) -> dict:
        """Delete an email account.

        Args:
            domain: Domain name
            user: Email username to delete

        Returns:
            API response
        """
        return self._delete(f"/domains/{domain}/email-accounts/{user}")

    def change_email_password(self, domain: str, user: str, password: str) -> dict:
        """Change password for an email account.

        Args:
            domain: Domain name
            user: Email username
            password: New password

        Returns:
            API response
        """
        return self._patch(
            f"/domains/{domain}/email-accounts/{user}",
            json={"password": password},
        )

    def set_email_quota(self, domain: str, user: str, quota: int) -> dict:
        """Set quota for an email account.

        Args:
            domain: Domain name
            user: Email username
            quota: New quota in MB (0 for unlimited)

        Returns:
            API response
        """
        return self._patch(
            f"/domains/{domain}/email-accounts/{user}",
            json={"quota": quota},
        )

    def get_email_account(self, domain: str, user: str) -> dict:
        """Get details for an email account.

        Args:
            domain: Domain name
            user: Email username

        Returns:
            Account details including quota and usage
        """
        return self._get(f"/domains/{domain}/email-accounts/{user}")

    # DNS / DKIM

    def get_dns_info(self, domain: str) -> dict:
        """Get DNS configuration for a domain.

        Returns MX, SPF, DKIM, and verification records as configured
        on the MXroute server.

        Args:
            domain: Domain name

        Returns:
            DNS configuration data
        """
        return self._get(f"/domains/{domain}/dns")

    def get_dkim_key(self, domain: str) -> Optional[str]:
        """Get the DKIM public key for a domain.

        Fetches DNS info and extracts the DKIM record value.

        Args:
            domain: Domain name

        Returns:
            DKIM public key string or None if not found
        """
        try:
            dns = self.get_dns_info(domain)
            if not isinstance(dns, dict):
                return None

            # Check for dkim key in response
            dkim = dns.get("dkim")
            if isinstance(dkim, dict):
                return dkim.get("value") or dkim.get("record")
            if isinstance(dkim, str):
                return dkim

            # Search through all keys for DKIM data
            for key, value in dns.items():
                if "dkim" in key.lower():
                    if isinstance(value, dict):
                        return value.get("value") or value.get("record")
                    if isinstance(value, str) and "DKIM1" in value:
                        return value

        except MXrouteAPIError:
            pass

        return None

    def get_verification_key(self) -> dict:
        """Get the domain verification key and TXT record info.

        Returns:
            Dict with 'name' and 'value' keys for the verification TXT record
        """
        response = self._get("/verification-key")
        if isinstance(response, dict):
            data = response.get("data", response)
            record = data.get("record", {})
            if record.get("name") and record.get("value"):
                return record
            # Fallback: construct from key field
            key = data.get("key", response.get("key", ""))
            if key:
                return {"name": key, "value": "domain-verified"}
        raise MXrouteAPIError("Could not parse verification key response")

    # Utility Methods

    def test_connection(self) -> bool:
        """Test the connection to MXroute API.

        Returns:
            True if connection successful
        """
        try:
            self.list_domains()
            return True
        except MXrouteAPIError:
            return False
