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
                return httpx.Response(self.fail_create_with, json={"message": "cannot create"})
            payload = json.loads(request.content)
            address = payload["address"]
            if address in self.conflict_addresses:
                return httpx.Response(422, json={"detail": "address already exists"})
            account = {"id": f"acc-{len(self.accounts) + 1}", "address": address}
            self.accounts[address] = {**account, "password": payload["password"]}
            return httpx.Response(201, json=account)
        if path == "/token" and request.method == "POST":
            payload = json.loads(request.content)
            account = self.accounts.get(payload["address"])
            if account is None or account["password"] != payload["password"]:
                return httpx.Response(401, json={"message": "Invalid credentials"})
            return httpx.Response(200, json={"token": f"tok-{account['id']}"})
        if path == "/messages":
            address = self._address_for(request.headers.get("authorization", ""))
            if address is None:
                return httpx.Response(401, json={"message": "Expired token"})
            return httpx.Response(200, json={"hydra:member": self.inboxes.get(address, [])})
        if path.startswith("/messages/"):
            address = self._address_for(request.headers.get("authorization", ""))
            if address is None:
                return httpx.Response(401, json={"message": "Expired token"})
            message_id = path.rsplit("/", 1)[-1]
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


class FakeMaildrop:
    """In-memory Maildrop.cc GraphQL API, wired into httpx.MockTransport."""

    def __init__(self, domain: str = "maildrop.cc") -> None:
        self.domain = domain
        self.mail: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[str] = []
        self.fail_with: int | None = None
        self.fail_once_with: int | None = None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def deliver(
        self,
        local: str,
        *,
        subject: str = "Your code",
        sender: str = "signup@example.com",
        body: str = "123456",
        html: str | None = None,
    ) -> str:
        rows = self.mail.setdefault(local, [])
        message_id = f"md-{len(rows) + 1}"
        raw = (
            f"From: Example Team <{sender}>\r\n"
            f"To: {local}@{self.domain}\r\n"
            f"Subject: {subject}\r\n"
            "Date: Sat, 29 Nov 2026 10:15:00 +0000\r\n"
            "MIME-Version: 1.0\r\n"
            'Content-Type: text/plain; charset="utf-8"\r\n'
            "\r\n"
            f"{body}\r\n"
        )
        rows.append(
            {
                "id": message_id,
                "headerfrom": f"Example Team <{sender}>",
                "mailfrom": sender,
                "subject": subject,
                "date": "Sat, 29 Nov 2026 10:15:00 +0000",
                "data": raw,
                "html": f"<p>{body}</p>" if html is None else html,
            }
        )
        return message_id

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if self.fail_once_with is not None:
            status, self.fail_once_with = self.fail_once_with, None
            return httpx.Response(status, json={"errors": [{"message": "slow down"}]})
        if self.fail_with is not None:
            return httpx.Response(self.fail_with, json={"errors": [{"message": "trouble"}]})
        payload = json.loads(request.content or b"{}")
        query = payload.get("query") or ""
        variables = payload.get("variables") or {}
        mailbox = variables.get("mailbox") or ""
        rows = self.mail.get(mailbox, [])
        if "message(mailbox" in query:
            for row in rows:
                if row["id"] == variables.get("id"):
                    return httpx.Response(200, json={"data": {"message": row}})
            return httpx.Response(200, json={"data": {"message": None}})
        if "inbox(mailbox" in query:
            fields = ("id", "subject", "headerfrom", "mailfrom", "date")
            listed = [{key: row[key] for key in fields} for row in rows]
            return httpx.Response(200, json={"data": {"inbox": listed}})
        return httpx.Response(200, json={"data": {}})
