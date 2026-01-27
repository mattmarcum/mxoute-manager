"""DirectAdmin API client for MXroute email management.

Uses the DirectAdmin HTTP API directly since community libraries lack
email/domain management methods.
"""

import os
from typing import Optional
from urllib.parse import urljoin

import requests


class DirectAdminAPIError(Exception):
    """Exception raised for DirectAdmin API errors."""

    def __init__(self, message: str, response: Optional[requests.Response] = None):
        self.message = message
        self.response = response
        super().__init__(self.message)


class DirectAdminAPI:
    """DirectAdmin API client for email and domain management."""

    def __init__(
        self,
        url: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ):
        """Initialize DirectAdmin client.

        Args:
            url: DirectAdmin server URL (e.g., https://server.mxrouting.net:2222)
            username: DirectAdmin username
            password: DirectAdmin password

        Environment variables used if parameters not provided:
            DIRECTADMIN_URL, DIRECTADMIN_USERNAME, DIRECTADMIN_PASSWORD
        """
        self.url = (url or os.environ.get("DIRECTADMIN_URL", "")).rstrip("/")
        self.username = username or os.environ.get("DIRECTADMIN_USERNAME", "")
        self.password = password or os.environ.get("DIRECTADMIN_PASSWORD", "")

        if not self.url:
            raise ValueError(
                "DirectAdmin URL required. Set DIRECTADMIN_URL environment variable."
            )
        if not self.username or not self.password:
            raise ValueError(
                "DirectAdmin credentials required. Set DIRECTADMIN_USERNAME and "
                "DIRECTADMIN_PASSWORD environment variables."
            )

        self.session = requests.Session()
        self.session.auth = (self.username, self.password)

    def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict] = None,
        data: Optional[dict] = None,
        json_response: bool = True,
    ) -> dict:
        """Make a request to the DirectAdmin API.

        Args:
            method: HTTP method (GET, POST)
            endpoint: API endpoint
            params: Query parameters
            data: POST data
            json_response: Whether to expect JSON response

        Returns:
            Response data as dict
        """
        url = urljoin(self.url + "/", endpoint.lstrip("/"))

        if json_response and params is None:
            params = {}
        if json_response and "json" not in endpoint:
            params["json"] = "yes"

        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                data=data,
                timeout=30,
            )
            response.raise_for_status()
        except requests.exceptions.HTTPError as e:
            raise DirectAdminAPIError(
                f"HTTP error: {e}", response=e.response
            ) from e
        except requests.exceptions.RequestException as e:
            raise DirectAdminAPIError(f"Request failed: {e}") from e

        if json_response:
            try:
                return response.json()
            except ValueError:
                # Some endpoints return URL-encoded data
                return self._parse_urlencoded(response.text)
        return {"raw": response.text}

    def _parse_urlencoded(self, text: str) -> dict:
        """Parse URL-encoded response from legacy API."""
        result = {}
        for line in text.strip().split("&"):
            if "=" in line:
                key, value = line.split("=", 1)
                result[key] = value
        return result

    def _get(self, endpoint: str, params: Optional[dict] = None, **kwargs) -> dict:
        """Make a GET request."""
        return self._request("GET", endpoint, params=params, **kwargs)

    def _post(self, endpoint: str, data: Optional[dict] = None, **kwargs) -> dict:
        """Make a POST request."""
        return self._request("POST", endpoint, data=data, **kwargs)

    # Domain Management

    def list_domains(self) -> list:
        """List all domains for the current user.

        Returns:
            List of domain names
        """
        response = self._get("/CMD_API_SHOW_DOMAINS")
        if isinstance(response, dict) and "list" in response:
            return response["list"]
        # Legacy format returns domains as numbered keys
        domains = [v for k, v in response.items() if k.startswith("list[")]
        if not domains:
            # Try another format
            domains = [v for k, v in response.items() if not k.startswith("error")]
        return domains

    def add_domain(
        self,
        domain: str,
        bandwidth: str = "unlimited",
        quota: str = "unlimited",
        ssl: bool = False,
        cgi: bool = False,
        php: bool = True,
    ) -> dict:
        """Add a domain to the account.

        Args:
            domain: Domain name to add
            bandwidth: Bandwidth limit (e.g., '1000' for 1GB, 'unlimited')
            quota: Disk quota (e.g., '100' for 100MB, 'unlimited')
            ssl: Enable SSL
            cgi: Enable CGI
            php: Enable PHP

        Returns:
            API response
        """
        data = {
            "action": "create",
            "domain": domain,
            "bandwidth": bandwidth,
            "quota": quota,
            "ssl": "ON" if ssl else "OFF",
            "cgi": "ON" if cgi else "OFF",
            "php": "ON" if php else "OFF",
        }
        return self._post("/CMD_API_DOMAIN", data=data)

    def delete_domain(self, domain: str) -> dict:
        """Delete a domain from the account.

        Args:
            domain: Domain name to delete

        Returns:
            API response
        """
        data = {
            "confirmed": "anything",
            "delete": "anything",
            "select0": domain,
        }
        return self._post("/CMD_API_DOMAIN", data=data)

    def get_domain_info(self, domain: str) -> dict:
        """Get information about a domain.

        Args:
            domain: Domain name

        Returns:
            Domain information
        """
        response = self._get(f"/CMD_API_DOMAIN?domain={domain}")
        return response

    # Email Account Management

    def list_email_accounts(self, domain: str) -> list:
        """List all email accounts for a domain.

        Args:
            domain: Domain name

        Returns:
            List of email usernames
        """
        response = self._get(f"/CMD_API_POP?domain={domain}&action=list")
        if isinstance(response, dict) and "list" in response:
            return response["list"]
        # Legacy format
        accounts = [v for k, v in response.items() if k.startswith("list[")]
        return accounts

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
            password: Account password
            quota: Mailbox quota in MB (0 for unlimited)

        Returns:
            API response
        """
        data = {
            "action": "create",
            "domain": domain,
            "user": user,
            "passwd": password,
            "passwd2": password,
            "quota": str(quota),
        }
        return self._post("/CMD_API_POP", data=data)

    def delete_email_account(self, domain: str, user: str) -> dict:
        """Delete an email account.

        Args:
            domain: Domain name
            user: Email username to delete

        Returns:
            API response
        """
        data = {
            "action": "delete",
            "domain": domain,
            "user": user,
        }
        return self._post("/CMD_API_POP", data=data)

    def change_email_password(self, domain: str, user: str, password: str) -> dict:
        """Change password for an email account.

        Args:
            domain: Domain name
            user: Email username
            password: New password

        Returns:
            API response
        """
        data = {
            "action": "modify",
            "domain": domain,
            "user": user,
            "passwd": password,
            "passwd2": password,
        }
        return self._post("/CMD_API_POP", data=data)

    def set_email_quota(self, domain: str, user: str, quota: int) -> dict:
        """Set quota for an email account.

        Args:
            domain: Domain name
            user: Email username
            quota: New quota in MB (0 for unlimited)

        Returns:
            API response
        """
        data = {
            "action": "modify",
            "domain": domain,
            "user": user,
            "quota": str(quota),
        }
        return self._post("/CMD_API_POP", data=data)

    def get_email_usage(self, domain: str, user: str) -> dict:
        """Get usage information for an email account.

        Args:
            domain: Domain name
            user: Email username

        Returns:
            Usage information including quota and disk usage
        """
        response = self._get(
            f"/CMD_API_POP?domain={domain}&action=full_list&user={user}"
        )
        return response

    # DNS / DKIM Management

    def get_dns_records(self, domain: str) -> dict:
        """Get DNS records for a domain from DirectAdmin.

        Args:
            domain: Domain name

        Returns:
            DNS records
        """
        return self._get(f"/CMD_API_DNS_CONTROL?domain={domain}")

    def get_dkim_key(self, domain: str) -> Optional[str]:
        """Get the DKIM public key for a domain.

        Args:
            domain: Domain name

        Returns:
            DKIM public key string or None if not found
        """
        try:
            response = self._get(f"/CMD_API_DNS_CONTROL?domain={domain}")

            # Look for DKIM record in DNS response
            for key, value in response.items():
                if "x._domainkey" in str(key) or "dkim" in str(key).lower():
                    if isinstance(value, str) and value.startswith("v=DKIM1"):
                        return value

            # Alternative: try the DKIM-specific endpoint
            dkim_response = self._get(
                f"/CMD_API_DNS_CONTROL?domain={domain}&action=select&dkim=yes",
                json_response=False,
            )
            if "v=DKIM1" in dkim_response.get("raw", ""):
                # Extract the DKIM key from the response
                raw = dkim_response["raw"]
                for line in raw.split("\n"):
                    if "v=DKIM1" in line:
                        return line.strip()

        except DirectAdminAPIError:
            pass

        return None

    def enable_dkim(self, domain: str) -> dict:
        """Enable DKIM for a domain (generates key if not exists).

        Args:
            domain: Domain name

        Returns:
            API response
        """
        data = {
            "domain": domain,
            "action": "dkim",
            "enable": "yes",
        }
        return self._post("/CMD_API_DNS_CONTROL", data=data)

    # Utility Methods

    def test_connection(self) -> bool:
        """Test the connection to DirectAdmin.

        Returns:
            True if connection successful
        """
        try:
            self.list_domains()
            return True
        except DirectAdminAPIError:
            return False

    def get_user_config(self) -> dict:
        """Get configuration for the current user.

        Returns:
            User configuration data
        """
        return self._get("/CMD_API_SHOW_USER_CONFIG")
