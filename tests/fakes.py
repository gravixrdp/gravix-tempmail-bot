from __future__ import annotations

import json
from typing import Any

import httpx

ADMIN_ID = 5610858626


class FakeMailApi:
    """In-memory copy of the Mail.TM REST API, wired into httpx.MockTransport."""

    def __init__(self, domain: str = "gravix.test") -> None:
        self.domain = domain
        self.accounts: dict[str, dict[str, Any]] = {}
        self.inboxes: dict[str, list[dict[str, Any]]] = {}
        self.attachments: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.fail_with: int | None = None
        self.fail_once_with: int | None = None
        self.fail_create_with: int | None = None
        self.conflict_addresses: set[str] = set()

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def deliver(self, address: str, *, subject: str = "Hello", sender: str = "team@example.com", body: str = "Hi") -> str:
        message_id = f"msg-{len(self.inboxes.get(address, [])) + 1}"
        self.inboxes.setdefault(address, []).append(
            {
                "id": message_id,
                "from": {"address": sender, "name": "Example Team"},
                "subject": subject,
                "intro": body[:60],
                "createdAt": "2026-11-29T10:15:00+00:00",
                "seen": False,
                "hasAttachments": False,
                "text": body,
                "html": [f"<p>{body}</p>"],
                "attachments": [],
            }
        )
        return message_id

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if self.fail_once_with is not None:
            status, self.fail_once_with = self.fail_once_with, None
            return httpx.Response(status, json={"message": "slow down"})
        if self.fail_with is not None:
            return httpx.Response(self.fail_with, json={"message": "upstream trouble"})
        path = request.url.path
        if path == "/domains":
            return httpx.Response(
                200,
                json={
                    "hydra:member": [
                        {"id": "d1", "domain": self.domain, "isActive": True, "isPrivate": False}
                    ]
                },
            )
        if path == "/accounts" and request.method == "POST":
            if self.fail_create_with is not None:
                return httpx.Response(self.fail_create_with, json={"message": "slow down"})
            payload = json.loads(request.content or b"{}")
            address = payload.get("address", "")
            if address in self.conflict_addresses or address in self.accounts:
                return httpx.Response(409, json={"message": "This address is already used"})
            account_id = f"acc-{len(self.accounts) + 1}"
            self.accounts[address] = {"id": account_id, "password": payload.get("password")}
            self.inboxes.setdefault(address, [])
            return httpx.Response(201, json={"id": account_id, "address": address})
        if path == "/token":
            payload = json.loads(request.content or b"{}")
            account = self.accounts.get(payload.get("address", ""))
            if account is None or account["password"] != payload.get("password"):
                return httpx.Response(401, json={"message": "Invalid credentials"})
            return httpx.Response(200, json={"token": f"tok-{account['id']}", "id": account["id"]})
        if path.startswith("/messages"):
            token = request.headers.get("authorization", "")
            address = self._address_for(token)
            if address is None:
                return httpx.Response(401, json={"message": "Expired token"})
            parts = path.strip("/").split("/")
            if len(parts) == 1:
                return httpx.Response(200, json={"hydra:member": self.inboxes.get(address, [])})
            message_id = parts[1]
            for item in self.inboxes.get(address, []):
                if item["id"] == message_id:
                    if request.method == "DELETE":
                        self.inboxes[address].remove(item)
                        return httpx.Response(204)
                    return httpx.Response(200, json=item)
            return httpx.Response(404, json={"message": "Not found"})
        if path.startswith("/accounts/") and request.method == "DELETE":
            token = request.headers.get("authorization", "")
            address = self._address_for(token)
            if address is None:
                return httpx.Response(401, json={"message": "Expired token"})
            self.accounts.pop(address, None)
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "Unknown route"})

    def _address_for(self, token: str) -> str | None:
        for address, account in self.accounts.items():
            if token == f"Bearer tok-{account['id']}":
                return address
        return None
