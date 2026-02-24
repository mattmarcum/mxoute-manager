"""Bitwarden/Vaultwarden CLI wrapper for password generation and vault storage.

Wraps the `bw` CLI tool via subprocess. Requires `bw` to be installed and
logged in (vault can be locked). No additional pip dependencies needed.
"""

import base64
import json
import os
import shutil
import subprocess

import click


class BitwardenError(Exception):
    """Exception raised for Bitwarden CLI errors."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(self.message)


class BitwardenClient:
    """Client for interacting with Bitwarden/Vaultwarden via the `bw` CLI."""

    def __init__(self):
        if not shutil.which("bw"):
            raise BitwardenError(
                "Bitwarden CLI (bw) not found in PATH. "
                "Install it: https://bitwarden.com/help/cli/"
            )

        # Verify logged in
        result = self._run(["status"], needs_session=False)
        status = json.loads(result)
        if status.get("status") == "unauthenticated":
            raise BitwardenError(
                "Not logged in to Bitwarden. Run: bw login"
            )

        self._session_key = None

    def _run(self, args, needs_session=True):
        """Run a bw CLI command and return stdout.

        All subprocess calls go through this method. Sets BW_NOINTERACTION=true
        and appends --session when needed.
        """
        cmd = ["bw"] + args

        if needs_session and self._session_key:
            cmd += ["--session", self._session_key]

        env = os.environ.copy()
        env["BW_NOINTERACTION"] = "true"

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, env=env, timeout=30
            )
        except subprocess.TimeoutExpired:
            raise BitwardenError(f"Bitwarden CLI timed out: bw {' '.join(args)}")

        if result.returncode != 0:
            error_msg = result.stderr.strip() or result.stdout.strip()
            raise BitwardenError(f"bw {args[0]} failed: {error_msg}")

        return result.stdout.strip()

    def generate_password(self, length=24):
        """Generate a strong password. Works without unlocking the vault."""
        return self._run(
            ["generate", "-ulns", "--length", str(length)],
            needs_session=False,
        )

    def unlock(self, password=None):
        """Unlock the vault and store the session key.

        Tries in order: provided password, BW_PASSWORD env var, interactive prompt.
        Uses --passwordenv to avoid exposing the password in the process list.
        """
        if password is None:
            password = os.environ.get("BW_PASSWORD")
        if password is None:
            password = click.prompt("Bitwarden master password", hide_input=True)

        # Pass password via environment variable to avoid exposure in ps/proc
        env = os.environ.copy()
        env["BW_NOINTERACTION"] = "true"
        env["_BW_UNLOCK_PW"] = password

        cmd = ["bw", "unlock", "--passwordenv", "_BW_UNLOCK_PW", "--raw"]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, env=env, timeout=30
            )
        except subprocess.TimeoutExpired:
            raise BitwardenError("Bitwarden CLI timed out: bw unlock")

        if result.returncode != 0:
            error_msg = result.stderr.strip() or result.stdout.strip()
            raise BitwardenError(f"bw unlock failed: {error_msg}")

        self._session_key = result.stdout.strip()

    def get_item(self, name):
        """Get a vault item by exact name. Returns the item dict or None.

        Tries `bw get item` first (direct lookup). If that fails due to
        multiple matches, falls back to `bw list items --search` with
        exact name filtering.
        """
        try:
            output = self._run(["get", "item", name])
            return json.loads(output)
        except BitwardenError:
            # Direct lookup fails when multiple items match the search term.
            # Fall back to list + exact name filter.
            return self.find_item(name)

    def get_items(self, names):
        """Get multiple vault items by exact name in a single CLI call.

        Returns a dict mapping name → item for each found entry.
        More efficient than calling get_item() multiple times.
        """
        try:
            output = self._run(["list", "items"])
        except BitwardenError:
            return {}

        names_set = set(names)
        result = {}
        for item in json.loads(output):
            if item.get("name") in names_set:
                result[item["name"]] = item
        return result

    def find_item(self, search):
        """Search for a vault item by name. Returns the first exact match or None."""
        try:
            output = self._run(["list", "items", "--search", search])
        except BitwardenError:
            return None

        items = json.loads(output)
        for item in items:
            if item.get("name") == search:
                return item
        return None

    def create_login_item(self, name, username, password, uri=None, notes=None):
        """Create a new login item in the vault."""
        item = {
            "type": 1,  # Login type
            "name": name,
            "login": {
                "username": username,
                "password": password,
                "uris": [{"uri": uri}] if uri else [],
            },
            "notes": notes,
        }

        encoded = base64.b64encode(json.dumps(item).encode()).decode()
        output = self._run(["create", "item", encoded])
        return json.loads(output)

    def update_item_password(self, item_id, new_password):
        """Update the password on an existing vault item."""
        output = self._run(["get", "item", item_id])
        item = json.loads(output)

        item["login"]["password"] = new_password

        encoded = base64.b64encode(json.dumps(item).encode()).decode()
        output = self._run(["edit", "item", item_id, encoded])
        return json.loads(output)

    def lock(self):
        """Lock the vault."""
        try:
            self._run(["lock"], needs_session=False)
        except BitwardenError:
            pass  # Already locked or not unlocked
        self._session_key = None
