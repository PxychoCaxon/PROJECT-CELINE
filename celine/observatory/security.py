import hmac
import json
import os
import re
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit, unquote

from aiohttp import web

HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}
SECRET = re.compile(
    r"password|secret|token(?!s)|api[_-]?key|authorization|webhook|database_url|cookie",
    re.I,
)
INLINE = re.compile(
    r"(?i)(?:postgres(?:ql)?://|https?://[^\s/]*@|https?://[^\s]*webhooks/|sk-[\w-]{12}|bearer\s+|(?:password|secret|token|api[_-]?key)\s*[:=]\s*)[^\s]*"
)
QUERY = re.compile(r"(https?://[^\s?#]+)[?#]\S+")


class Access:
    def __init__(self):
        host = os.getenv("CELINE_OBSERVATORY_TAILSCALE_HOST", "").lower()
        self.tail_host = (
            host if re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", host) else None
        )
        self.keys = {}
        for role in ("view", "diagnostics", "owner"):
            key = os.getenv("CELINE_OBSERVATORY_" + role.upper(), "")
            if (
                24 <= len(key) <= 256
                and key.isascii()
                and key.isprintable()
                and key.strip() == key
            ):
                self.keys.setdefault(key, role)
        values = {
            v
            for k, v in os.environ.items()
            if v
            and (
                SECRET.search(k)
                or k.endswith(("_KEY", "_URL"))
                or k.startswith("CELINE_OBSERVATORY_")
            )
        }
        try:
            if os.getenv("DATABASE_URL"):
                values.add(unquote(urlsplit(os.environ["DATABASE_URL"]).password or ""))
            elif Path("/run/celine-db/password").is_file():
                values.add(Path("/run/celine-db/password").read_text().strip())
        except (ValueError, OSError):
            self.keys.clear()
        self.secrets = sorted(filter(None, values), key=len, reverse=True)
        self.failed = deque(maxlen=20)
        self.requests = deque(maxlen=120)

    def authorize(self, req):
        origin = req.headers.get("Origin")
        remote = self.tail_host is not None and req.host.lower() == self.tail_host
        expected = (
            f"https://{self.tail_host}" if remote else f"{req.scheme}://{req.host}"
        )
        if (
            not remote
            and not re.fullmatch(
                r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?", req.host
            )
            or origin
            and origin != expected
            or req.headers.get("Sec-Fetch-Site", "same-origin")
            not in ("none", "same-origin")
        ):
            raise web.HTTPForbidden()
        now = time.monotonic()
        if len(self.failed) == 20 and now - self.failed[0] < 30:
            raise web.HTTPTooManyRequests()
        for key, role in self.keys.items():
            if hmac.compare_digest(
                req.headers.get("Authorization", "").encode(),
                ("Bearer " + key).encode(),
            ):
                if len(self.requests) == 120 and now - self.requests[0] < 10:
                    raise web.HTTPTooManyRequests()
                self.requests.append(now)
                return "view" if req.headers.get("X-Privacy") == "1" else role
        self.failed.append(now)
        raise web.HTTPUnauthorized()

    def clean(self, value):
        if isinstance(value, dict):
            return {
                self.clean(str(k)): "[masked]"
                if SECRET.search(str(k))
                else self.clean(v)
                for k, v in value.items()
            }
        if isinstance(value, (tuple, list, deque)):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for s in self.secrets:
                value = value.replace(s, "[masked]")
            return QUERY.sub(r"\1", INLINE.sub("[masked]", value))
        if isinstance(value, int) and abs(value) > 2**53 - 1:
            return str(value)
        return value

    def encode(self, data):
        return self.serialize(self.clean(data))

    def serialize(self, data):
        raw = json.dumps(
            data, default=str, allow_nan=False, ensure_ascii=False
        ).encode()
        if len(raw) > 2_500_000:
            raise web.HTTPRequestEntityTooLarge(max_size=2500000, actual_size=len(raw))
        return raw
