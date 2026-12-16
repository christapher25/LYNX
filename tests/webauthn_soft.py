"""A software WebAuthn authenticator for tests (no real device, no biometric). Makes "none"-attestation registrations and ES256 assertions with the knobs
the tests need: origin, RP ID, user verification flag, sign counter."""
import hashlib
import json
import os

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

UP, UV, AT = 0x01, 0x04, 0x40


def _client_data(kind, challenge_b64, origin):
    return json.dumps({"type": kind, "challenge": challenge_b64, "origin": origin, "crossOrigin": False}).encode()


class SoftAuthenticator:
    def __init__(self, rp_id="lynx.example", origin="https://lynx.example"):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.rp_id, self.origin, self.counter = rp_id, origin, 0

    @property
    def cid(self):
        return bytes_to_base64url(self.credential_id)

    def _cose(self):
        n = self.key.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})

    def register(self, options_json, *, origin=None, rp_id=None, uv=True, credential_id=None):
        o = json.loads(options_json)
        cid = credential_id or self.credential_id
        rp_hash = hashlib.sha256((rp_id or self.rp_id).encode()).digest()
        flags = UP | AT | (UV if uv else 0)
        auth = rp_hash + bytes([flags]) + self.counter.to_bytes(4, "big") + b"\x00" * 16 + len(cid).to_bytes(2, "big") + cid + self._cose()
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})
        return {"id": bytes_to_base64url(cid), "rawId": bytes_to_base64url(cid), "type": "public-key",
                "response": {"clientDataJSON": bytes_to_base64url(_client_data("webauthn.create", o["challenge"], origin or self.origin)),
                             "attestationObject": bytes_to_base64url(att)}, "clientExtensionResults": {}}

    def sign_in(self, options_json, user_handle, *, origin=None, rp_id=None, uv=True, counter=None, challenge=None):
        o = json.loads(options_json)
        self.counter = self.counter + 1 if counter is None else counter
        cd = _client_data("webauthn.get", challenge or o["challenge"], origin or self.origin)
        auth = hashlib.sha256((rp_id or self.rp_id).encode()).digest() + bytes([UP | (UV if uv else 0)]) + self.counter.to_bytes(4, "big")
        sig = self.key.sign(auth + hashlib.sha256(cd).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": self.cid, "rawId": self.cid, "type": "public-key", "clientExtensionResults": {},
                "response": {"clientDataJSON": bytes_to_base64url(cd), "authenticatorData": bytes_to_base64url(auth), "signature": bytes_to_base64url(sig),
                             "userHandle": bytes_to_base64url(user_handle.encode()) if user_handle else None}}
