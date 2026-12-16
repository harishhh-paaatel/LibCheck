"""How an email actually leaves the building. Two senders with the same tiny interface."""

import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Protocol

from app.settings import Settings


class Sender(Protocol):
    def send(self, to_email: str, subject: str, body: str, message_id: str) -> None: ...


def _build(settings: Settings, to_email: str, subject: str, body: str, message_id: str):
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = to_email
    message["Subject"] = subject
    message["Message-ID"] = f"<{message_id}@libcheck.local>"
    message.set_content(body)
    return message


class FileSender:
    """Development: write each email to a .eml file. Nothing leaves the machine."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.folder = Path(settings.email_dir)

    def send(self, to_email: str, subject: str, body: str, message_id: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        message = _build(self.settings, to_email, subject, body, message_id)
        (self.folder / f"{message_id}.eml").write_bytes(bytes(message))


class SmtpSender:
    """Docker Compose: talk SMTP to Mailpit (a fake mail server that catches everything)."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def send(self, to_email: str, subject: str, body: str, message_id: str) -> None:
        message = _build(self.settings, to_email, subject, body, message_id)
        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=10) as smtp:
            smtp.send_message(message)


def make_sender(settings: Settings) -> Sender:
    return SmtpSender(settings) if settings.email_backend == "smtp" else FileSender(settings)
