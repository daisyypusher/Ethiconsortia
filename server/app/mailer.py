import asyncio
import json
import urllib.request

from .config import settings


def _send(to: str, subject: str, html: str):
    body = json.dumps({
        "sender": {"name": settings.mail_from_name, "email": settings.mail_from},
        "to": [{"email": to}], "subject": subject, "htmlContent": html}).encode()
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email", data=body, method="POST",
        headers={"api-key": settings.brevo_api_key, "content-type": "application/json",
                 "accept": "application/json", "user-agent": "ethiconsortia"})
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


async def send_mail(to: str, subject: str, html: str):
    try:
        await asyncio.to_thread(_send, to, subject, html)
    except Exception as e:                       # never crash the request over mail
        print("mail failed:", e)