"""Talks to the gateway. This is the agent's only way to reach any tool."""
import time
import uuid

import httpx

DONE = {"executed", "rejected", "expired", "failed"}


class Gateway:
    def __init__(self, token, url="http://127.0.0.1:8000", http=None, sleep=time.sleep):
        self.http = http or httpx.Client(base_url=url, timeout=30)
        self.headers = {"Authorization": f"Bearer {token}"}
        self.sleep = sleep

    def _request(self, method, path, **options):
        for attempt in range(4):
            try:
                reply = self.http.request(method, path, headers=self.headers, **options)
                break
            except httpx.TransportError:
                if attempt == 3:
                    raise
                self.sleep(2 ** attempt)
        if reply.status_code == 401:
            raise PermissionError("The gateway didn't accept the agent's token.")
        if reply.status_code >= 400:
            return {"status": "failed", "verdict": None, "reasons": [], "result": {"error": f"HTTP {reply.status_code}: {reply.text[:300]}"}}
        return reply.json()

    def act(self, tool, args, reason=""):
        # One new ID per proposal. A network retry reuses the same body, so it can't pay twice.
        body = {"call_id": f"call_{uuid.uuid4().hex}", "tool": tool, "args": args, "agent_reason": reason[:2000]}
        return self._request("POST", "/v1/actions", json=body)

    def wait(self, decision, seconds):
        """Wait for a manager to decide. Never proposes the action again."""
        deadline = time.monotonic() + seconds
        while decision["status"] not in DONE and time.monotonic() < deadline:
            self.sleep(1)
            latest = self._request("GET", f"/v1/actions/{decision['action_id']}")
            if latest.get("verdict"):  # ignore a passing error and ask again
                decision = latest
        return decision
