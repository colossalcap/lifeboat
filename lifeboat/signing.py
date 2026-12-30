"""HMAC-SHA256 signatures on warning readings."""
import hashlib
import hmac

from .models import Reading

DEV_SECRET = "dev-secret-change-me"          # for tests and offline demos only
PUBLIC_SECRETS = frozenset({"", DEV_SECRET, "replace-with-a-long-random-string"})   # last: .env.example


def is_private(secret: str) -> bool:
    """False for an empty key or one that anyone can read in this repository."""
    return secret.strip() not in PUBLIC_SECRETS


def _payload(r: Reading) -> bytes:
    return f"{r.source}|{r.level}|{r.ts:.3f}|{r.expires_at:.3f}".encode()


def sign(r: Reading, secret: str) -> Reading:
    sig = hmac.new(secret.encode(), _payload(r), hashlib.sha256).hexdigest()
    return Reading(r.source, r.level, r.ts, r.expires_at, sig)


def verify(r: Reading, secret: str) -> bool:
    if not r.sig:
        return False
    expect = hmac.new(secret.encode(), _payload(r), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expect, r.sig)
