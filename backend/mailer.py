"""Outgoing email: card delivery and contact notifications.

When SMTP is not configured the message is written to
backend/data/outbox.jsonl and reported as "dry-run", so the whole flow can be
tested locally without an email account.
"""

from __future__ import annotations

import html as html_lib
import json
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

_lock = threading.Lock()


def _write_outbox(data_dir: Path, entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False)
    with _lock:
        try:
            folder = Path(data_dir)
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / "outbox.jsonl", "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            # Serverless filesystems can be read-only; the email result is
            # still returned to the admin panel, so this log is optional.
            pass


def send_email(cfg, data_dir: Path, to_email: str, subject: str, text: str, html_body: str) -> tuple[str, str]:
    """Return (status, detail) where status is sent | dry-run | failed."""
    smtp = cfg.smtp
    if not smtp.configured:
        _write_outbox(
            data_dir,
            {
                "created_at": time.time(),
                "to": to_email,
                "subject": subject,
                "text": text,
                "html": html_body,
                "status": "dry-run",
            },
        )
        return "dry-run", "SMTP is not configured. The email was saved to backend/data/outbox.jsonl."

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((smtp.sender_name or "Portfolio", smtp.sender))
    message["To"] = to_email
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")

    try:
        context = ssl.create_default_context()
        if smtp.ssl:
            with smtplib.SMTP_SSL(smtp.host, smtp.port, timeout=20, context=context) as client:
                client.ehlo()
                if smtp.user:
                    client.login(smtp.user, smtp.password)
                client.send_message(message)
        else:
            with smtplib.SMTP(smtp.host, smtp.port, timeout=20) as client:
                client.ehlo()
                if smtp.starttls:
                    client.starttls(context=context)
                    client.ehlo()
                if smtp.user:
                    client.login(smtp.user, smtp.password)
                client.send_message(message)
        _write_outbox(
            data_dir,
            {"created_at": time.time(), "to": to_email, "subject": subject, "status": "sent"},
        )
        return "sent", "Email sent."
    except Exception as exc:  # network, auth, DNS, ...
        detail = f"{type(exc).__name__}: {exc}"[:300]
        _write_outbox(
            data_dir,
            {
                "created_at": time.time(),
                "to": to_email,
                "subject": subject,
                "status": "failed",
                "error": detail,
            },
        )
        return "failed", "The email could not be sent. Check the SMTP settings."


def card_email(profile: dict, card_url: str, recipient_name: str, note: str) -> tuple[str, str, str]:
    name = profile.get("name") or "Bibhushan Shree Bastola"
    role = profile.get("role") or "Frontend Developer"
    location = profile.get("location") or ""
    greeting = f"Hi {recipient_name}," if recipient_name else "Hi,"
    personal = (note or "").strip()
    lines = [greeting, ""]
    if personal:
        lines += [personal, ""]
    lines += [
        f"Here is my digital visiting card — {name}, {role}.",
        "",
        card_url,
        "",
        "Open the link to call, email, or save my contact details to your phone.",
        "",
        f"— {name}",
    ]
    if location:
        lines.append(location)
    text = "\n".join(lines)

    safe_note = html_lib.escape(personal or "").replace("\n", "<br>")
    intro = f"<p style=\"margin:0 0 16px\">{safe_note}</p>" if safe_note else ""
    html_body = f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#0b0910;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;color:#eae6f3">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;margin:0 auto;background:#14111e;border:1px solid #2a2438;border-radius:18px">
    <tr><td style="padding:28px">
      <p style="margin:0 0 8px;font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#a78bfa">Digital visiting card</p>
      <h1 style="margin:0 0 4px;font-size:24px;line-height:1.2;color:#f6f3ff">{html_lib.escape(name)}</h1>
      <p style="margin:0 0 20px;font-size:14px;color:#b6aecb">{html_lib.escape(role)}{(' &middot; ' + html_lib.escape(location)) if location else ''}</p>
      {intro}
      <p style="margin:0 0 22px;font-size:15px;line-height:1.6;color:#d8d2e6">Here is my digital visiting card. Open it to call, email, or save my contact details.</p>
      <p style="margin:0 0 26px"><a href="{html_lib.escape(card_url)}" style="display:inline-block;padding:13px 22px;border-radius:12px;background:#8b5cf6;color:#fff;text-decoration:none;font-weight:600;font-size:15px">Open my card</a></p>
      <p style="margin:0;font-size:12px;color:#8f88a3;word-break:break-all">{html_lib.escape(card_url)}</p>
    </td></tr>
  </table>
</body></html>"""
    return f"{name} sent you a digital visiting card", text, html_body


def contact_email(profile: dict, sender_name: str, sender_email: str, message: str) -> tuple[str, str, str]:
    subject = f"Portfolio enquiry from {sender_name}"
    text = (
        f"New message from your portfolio contact form.\n\n"
        f"Name: {sender_name}\nEmail: {sender_email}\n\n{message}\n"
    )
    safe_message = html_lib.escape(message).replace("\n", "<br>")
    html_body = f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#0b0910;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;color:#eae6f3">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#14111e;border:1px solid #2a2438;border-radius:18px">
    <tr><td style="padding:26px">
      <p style="margin:0 0 6px;font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#a78bfa">Portfolio message</p>
      <h1 style="margin:0 0 18px;font-size:20px;color:#f6f3ff">{html_lib.escape(sender_name)}</h1>
      <p style="margin:0 0 18px;font-size:14px;color:#b6aecb">{html_lib.escape(sender_email)}</p>
      <div style="padding:16px;border-radius:12px;background:#0f0d17;border:1px solid #2a2438;font-size:15px;line-height:1.6;color:#e2dcef">{safe_message}</div>
    </td></tr>
  </table>
</body></html>"""
    return subject, text, html_body
