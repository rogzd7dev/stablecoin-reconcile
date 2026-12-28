"""Injectable network transport.

Production code uses :class:`HttpTransport` (urllib, no API keys, public
endpoints only). Tests inject :class:`MockTransport` with canned responses,
so the whole suite runs offline.
"""
from __future__ import annotations

import json
import urllib.request


class Transport:
    """Interface: request_json(method, url, payload) -> parsed JSON object."""

    def request_json(self, method: str, url: str, payload=None):
        raise NotImplementedError


class HttpTransport(Transport):
    def __init__(self, timeout: float = 20.0, user_agent: str = "stablecoin-reconcile/1.0"):
        self.timeout = timeout
        self.user_agent = user_agent

    def request_json(self, method: str, url: str, payload=None):
        data = None
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))


class MockTransport(Transport):
    """Deterministic transport for tests.

    ``routes`` maps (method, url_substring) -> response object or callable
    taking (method, url, payload) and returning a response object.
    Every call is recorded in ``calls`` for assertions.
    """

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def add(self, method: str, url_substring: str, response):
        self.routes[(method, url_substring)] = response
        return self

    def request_json(self, method: str, url: str, payload=None):
        self.calls.append((method, url, payload))
        for (m, sub), resp in self.routes.items():
            if m == method and sub in url:
                if callable(resp):
                    return resp(method, url, payload)
                return resp
        raise KeyError(f"MockTransport: no route for {method} {url}")
