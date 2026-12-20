import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from google.auth import jwt
from google.auth.crypt import RSASigner
from google.oauth2 import id_token


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client")
    key = generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    # Only replace the provider's key download. Verify actual signed token bytes.
    monkeypatch.setattr(id_token, "_fetch_certs", lambda *args: {"test": public})

    def issue(subject, nonce, **changes):
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com", "aud": "test-client", "sub": subject,
            "nonce": nonce, "iat": now, "exp": now + 120,
        }
        return jwt.encode(RSASigner(key, "test"), claims | changes).decode()

    return issue
