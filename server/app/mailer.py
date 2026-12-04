import asyncio
import json
import urllib.request

from .config import settings


def _send(to: str, subject: str, html: str):
    body = json.dumps({
        "token": settings.mail_script_token, "to": to, "subject": subject,
        "html": html, "name": settings.mail_from_name}).encode()
    req = urllib.request.Request(
        settings.mail_script_url, data=body, method="POST",
        headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()


async def send_mail(to: str, subject: str, html: str):
    try:
        await asyncio.to_thread(_send, to, subject, html)
    except Exception as e:                       # never crash the request over mail
        print("mail failed:", e)