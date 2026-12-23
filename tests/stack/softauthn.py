"""A software passkey for live tests: ES256 resident credentials with "none" attestation.

It reads the options Keycloak's pages hand to `navigator.credentials` and returns the form fields the theme's scripts
post (webauthnRegister.js, webauthnAuthenticate.js, passkeys.ftl). The keyword arguments of `assertion` produce the
faulty responses a server has to refuse.
"""
import base64
import hashlib
import json
import re
import secrets
import struct

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

UP, UV, AT = 0x01, 0x04, 0x40


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def cbor(value) -> bytes:
    """The subset of CBOR that attestation objects and COSE keys use."""
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        size = 1 if n < 256 else 2 if n < 65536 else 4
        return bytes([major << 5 | {1: 24, 2: 25, 4: 26}[size]]) + n.to_bytes(size, "big")

    if isinstance(value, int):
        return head(0, value) if value >= 0 else head(1, -1 - value)
    if isinstance(value, bytes):
        return head(2, len(value)) + value
    if isinstance(value, str):
        return head(3, len(value.encode())) + value.encode()
    return head(5, len(value)) + b"".join(cbor(k) + cbor(v) for k, v in value.items())


def options(html: str) -> dict:
    """The arguments of the page's WebAuthn call: `name : <JavaScript string or number>` in an inline script."""
    found = {}
    for name in ("challenge", "rpId", "userid", "userVerification", "userVerificationRequirement"):
        match = re.search(rf'\b{name}\s*:\s*("(?:[^"\\]|\\.)*")', html)
        if match:
            text = re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", match.group(1)).replace("\\'", "'").replace("\\/", "/")
            found[name] = json.loads(text)
    assert "challenge" in found and "rpId" in found, "no WebAuthn options on this page"
    return found


class Passkey:
    """One authenticator holding one resident credential."""

    def __init__(self, origin: str):
        self.origin = origin
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = secrets.token_bytes(32)
        self.user_handle = None
        self.counter = 0

    def _client_data(self, kind: str, challenge: str, origin: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False},
                          separators=(",", ":")).encode()

    def _auth_data(self, rp_id: str, flags: int) -> bytes:
        self.counter += 1
        return hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + struct.pack(">I", self.counter)

    def registration(self, html: str, label: str = "test passkey") -> dict:
        opts = options(html)
        self.user_handle = unb64(opts["userid"])
        numbers = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        attested = bytes(16) + struct.pack(">H", len(self.credential_id)) + self.credential_id + cbor(cose)
        auth_data = self._auth_data(opts["rpId"], UP | UV | AT) + attested
        return {"clientDataJSON": b64(self._client_data("webauthn.create", opts["challenge"], self.origin)),
                "attestationObject": b64(cbor({"fmt": "none", "attStmt": {}, "authData": auth_data})),
                "publicKeyCredentialId": b64(self.credential_id), "authenticatorLabel": label,
                "transports": "internal", "authenticatorAttachment": "platform", "error": ""}

    def assertion(self, html: str, user_verified: bool = True, origin: str = None, key=None) -> dict:
        opts = options(html)
        client_data = self._client_data("webauthn.get", opts["challenge"], origin or self.origin)
        auth_data = self._auth_data(opts["rpId"], UP | UV if user_verified else UP)
        signature = (key or self.key).sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return {"clientDataJSON": b64(client_data), "authenticatorData": b64(auth_data), "signature": b64(signature),
                "credentialId": b64(self.credential_id), "userHandle": b64(self.user_handle or b""), "error": ""}
