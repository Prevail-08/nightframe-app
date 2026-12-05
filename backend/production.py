"""Production requirements shared by the HTTP server and its readiness probe."""

import ipaddress
import os
import re
import secrets
from dataclasses import dataclass
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import BoundedSemaphore
from urllib.parse import urlsplit

DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")


@dataclass(frozen=True)
class Production:
    origin: str
    host: str
    token: str

    @classmethod
    def from_env(cls):
        origin = os.environ.get("NIGHTFRAME_PUBLIC_ORIGIN", "")
        parts = urlsplit(origin)
        if not DOMAIN.fullmatch(parts.netloc) or origin != "https://" + parts.netloc:
            raise ValueError("NIGHTFRAME_PUBLIC_ORIGIN must be https:// followed by the public hostname.")
        token = os.environ.get("NIGHTFRAME_PROXY_TOKEN", "")
        if not TOKEN.fullmatch(token):
            raise ValueError("NIGHTFRAME_PROXY_TOKEN must contain 32–128 URL-safe characters.")
        if os.environ.get("NIGHTFRAME_MAIL_MODE", "").lower() == "outbox":
            raise ValueError("Use disabled mail or SMTP in production.")
        return cls(origin, parts.netloc, token)

    def client(self, headers):
        if headers.get_all("Host") != [self.host]:
            return None
        proofs = headers.get_all("X-Nightframe-Proxy-Token", [])
        if len(proofs) != 1 or not secrets.compare_digest(proofs[0].encode("utf-8"), self.token.encode("ascii")):
            return None
        addresses = headers.get_all("X-Nightframe-Client-IP", [])
        try:
            address = addresses[0] if len(addresses) == 1 else ""
            return str(ipaddress.ip_address(address)) if "%" not in address else None
        except ValueError:
            return None


class ProductionServer(ThreadingHTTPServer):
    request_queue_size = 64
    slots = BoundedSemaphore(32)

    def process_request(self, request, client_address):
        if not self.slots.acquire(timeout=1):
            self.shutdown_request(request)
            return
        request.settimeout(30)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def check():
    from sys import argv

    config = Production.from_env()
    connection = HTTPConnection("127.0.0.1", int(argv[1]) if len(argv) > 1 else 8000, timeout=4)
    try:
        connection.request("GET", "/healthz", headers={
            "Host": config.host,
            "X-Nightframe-Proxy-Token": config.token,
            "X-Nightframe-Client-IP": "127.0.0.1",
        })
        return connection.getresponse().status != 200
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(check())
