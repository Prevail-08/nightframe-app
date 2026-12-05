"""Account email via SMTP or an explicit, local developer outbox."""

import logging
import os
import secrets
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from threading import BoundedSemaphore
from urllib.parse import quote, urlsplit

LOG = logging.getLogger(__name__)


class AccountMail:
    def __init__(self, directory, *, origin):
        self.mode = os.environ.get("NIGHTFRAME_MAIL_MODE", "disabled").lower()
        if self.mode not in ("disabled", "outbox", "smtp"):
            raise ValueError("NIGHTFRAME_MAIL_MODE must be disabled, outbox, or smtp.")
        self.origin = os.environ.get("NIGHTFRAME_PUBLIC_ORIGIN", origin).rstrip("/")
        parts = urlsplit(self.origin)
        if parts.username or parts.password or not parts.hostname or parts.path or parts.query or parts.fragment or (
            parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"))
        ):
            raise ValueError("Configure an HTTPS public origin or a loopback HTTP origin.")
        self.outbox = directory / "account-outbox"
        self.host = os.environ.get("NIGHTFRAME_SMTP_HOST", "")
        self.sender = os.environ.get("NIGHTFRAME_SMTP_FROM", "")
        self.username = os.environ.get("NIGHTFRAME_SMTP_USER", "")
        self.password = os.environ.get("NIGHTFRAME_SMTP_PASSWORD", "")
        self.implicit_tls = os.environ.get("NIGHTFRAME_SMTP_TLS", "starttls") == "implicit"
        self.port = int(os.environ.get("NIGHTFRAME_SMTP_PORT", "465" if self.implicit_tls else "587"))
        if self.mode == "smtp" and (not self.host or "@" not in self.sender or not 1 <= self.port <= 65535
                                    or bool(self.username) != bool(self.password)):
            raise ValueError("SMTP requires a host, sender address, and a complete optional login.")
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="account-mail") if self.mode == "smtp" else None
        self.slots = BoundedSemaphore(16)

    def send(self, email, purpose, token):
        if self.mode == "disabled":
            return
        message = EmailMessage()
        message["From"] = self.sender or "Nightframe <nightframe@localhost>"
        message["To"] = email
        resetting = purpose == "reset"
        message["Subject"] = "Reset your Nightframe password" if resetting else "Verify your Nightframe email"
        url = self.origin + ("/account/reset" if resetting else "/account/verify") + "#token=" + quote(token, safe="")
        message.set_content(f"{message['Subject']}\n\n{url}\n\nThis is a private, single-use link. "
                            "If you did not make this request, you can ignore this message.\n")
        if self.mode == "outbox":
            try:
                self.outbox.mkdir(mode=0o700, exist_ok=True)
                path = self.outbox / (secrets.token_hex(16) + ".eml")
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                    handle.write(message.as_bytes())
            except OSError:
                LOG.warning("The Nightframe development outbox could not be written.")
        elif self.worker and self.slots.acquire(blocking=False):
            self.worker.submit(self.deliver, message)
        else:
            LOG.warning("The Nightframe mail queue is full.")

    def deliver(self, message):
        try:
            context = ssl.create_default_context()
            if self.implicit_tls:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=6, context=context) as connection:
                    self.send_message(connection, message)
            else:
                with smtplib.SMTP(self.host, self.port, timeout=6) as connection:
                    connection.starttls(context=context)
                    self.send_message(connection, message)
        except (OSError, smtplib.SMTPException, ValueError):
            LOG.warning("The Nightframe SMTP service could not accept an account message.")
        finally:
            self.slots.release()

    def send_message(self, connection, message):
        if self.username:
            connection.login(self.username, self.password)
        connection.send_message(message)
