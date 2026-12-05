"""Small bounded, process-local HTTP cache for metadata providers."""
import json
import re
import time
from collections import OrderedDict
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(Exception):
    def __init__(self, provider, code="offline", retry_after=None):
        self.provider = provider
        self.code = code
        self.retry_after = retry_after

    def public(self):
        result = {"provider": self.provider, "code": self.code}
        if self.retry_after is not None:
            result["retry_after"] = self.retry_after
        return result


class SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, url):
        old, new = urlsplit(request.full_url), urlsplit(url)
        if new.scheme != "https" or new.netloc != old.netloc:
            return None
        return super().redirect_request(request, file, code, message, headers, url)


def retry_after(headers):
    value = (headers.get("Retry-After") or "").strip()
    if value.isdecimal():
        return max(1, int(value))
    if value:
        try:
            return max(1, int(parsedate_to_datetime(value).timestamp() - time.time()))
        except (ValueError, TypeError, OverflowError):
            pass
    reset = headers.get("X-RateLimit-Reset", "")
    return max(1, int(reset) - int(time.time())) if reset.isdecimal() else 60


class ProviderHTTP:
    def __init__(self, name, base, authorization=None, api_key=None, *, request_interval=0):
        self.name = name
        self.base = base
        self.authorization = authorization
        self.api_key = api_key
        self.opener = build_opener(SameHostRedirect())
        self.lock = Lock()
        self.cache = OrderedDict()
        self.cooldown = 0
        self.unavailable = None
        self.request_interval = request_interval
        self.last_request = 0.0

    def json(self, path="", *, params=None, body=None, ttl=180):
        query = urlencode(sorted((params or {}).items()))
        payload = json.dumps(body, sort_keys=True).encode() if body is not None else None
        key = (path, query, payload)
        # One in-flight request per provider, also collapsing concurrent cache misses.
        with self.lock:
            now = time.monotonic()
            cached = self.cache.get(key)
            if cached and cached[0] > now:
                self.cache.move_to_end(key)
                return cached[1]
            if now < self.cooldown:
                raise ProviderError(self.name, self.unavailable, max(1, int(self.cooldown - now + 1)))
            headers = {"Accept": "application/json", "User-Agent": "Nightframe/1.0"}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            if self.authorization:
                headers["Authorization"] = f"Bearer {self.authorization}"
            elif self.api_key:
                query = urlencode({**(params or {}), "api_key": self.api_key})
            delay = self.last_request + self.request_interval - now
            if delay > 0:
                time.sleep(delay)
            self.last_request = time.monotonic()
            request = Request(self.base + path + ("?" + query if query else ""), data=payload, headers=headers)
            try:
                with self.opener.open(request, timeout=5) as response:
                    raw = response.read(2_500_001)
                    if len(raw) > 2_500_000:
                        raise ProviderError(self.name, "invalid_response")
                    result = json.loads(raw)
                    if response.headers.get("X-RateLimit-Remaining") == "0":
                        self.pause("rate_limited", retry_after(response.headers))
            except HTTPError as error:
                try:
                    if error.code == 429:
                        delay = retry_after(error.headers)
                        self.pause("rate_limited", delay)
                        raise ProviderError(self.name, "rate_limited", delay) from None
                    if error.code == 404:
                        raise ProviderError(self.name, "not_found") from None
                    if self.name == "tmdb" and error.code in (401, 403):
                        self.pause("invalid_credentials", 30)
                        raise ProviderError(self.name, "invalid_credentials") from None
                    self.pause("offline", 20)
                    raise ProviderError(self.name) from None
                finally:
                    error.close()
            except (OSError, ValueError, URLError):
                self.pause("offline", 20)
                raise ProviderError(self.name) from None
            self.cache[key] = (time.monotonic() + ttl, result)
            self.cache.move_to_end(key)
            while len(self.cache) > 96:
                self.cache.popitem(last=False)
            return result

    def pause(self, code, seconds):
        self.unavailable = code
        self.cooldown = time.monotonic() + seconds


def environment_values(root, names):
    import os

    values = {}
    path = root / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() in names:
                values[key.strip()] = value.strip().strip("'\"")
    values.update({name: os.environ[name].strip() for name in names if name in os.environ})
    return values


def settings(root):
    values = environment_values(root, {"TMDB_READ_TOKEN", "TMDB_API_KEY", "NIGHTFRAME_REGION"})
    region = values.get("NIGHTFRAME_REGION", "US").upper()
    return values.get("TMDB_READ_TOKEN", ""), values.get("TMDB_API_KEY", ""), (
        region if re.fullmatch("[A-Z]{2}", region) else "US"
    )

