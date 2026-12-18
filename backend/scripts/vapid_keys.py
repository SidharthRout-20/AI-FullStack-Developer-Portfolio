"""Make the key pair for Tara's own phone notifications (Web Push). Run once:

    python backend/scripts/vapid_keys.py

Then set on the backend (Vercel → Settings → Environment Variables), and redeploy:
    VAPID_PUBLIC_KEY   the first line
    VAPID_PRIVATE_KEY  the second line (secret: never commit it)
    VAPID_SUBJECT      mailto:you@example.com
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


key = ec.generate_private_key(ec.SECP256R1())
public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
private = key.private_numbers().private_value.to_bytes(32, "big")
print(f"VAPID_PUBLIC_KEY={b64(public)}")
print(f"VAPID_PRIVATE_KEY={b64(private)}")
