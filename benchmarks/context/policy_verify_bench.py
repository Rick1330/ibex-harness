#!/usr/bin/env python3
"""Microbenchmark for context policy-snapshot verification.

Measures one ``PolicySnapshotVerifier.verify`` call (RS256 verify, strict JCS
canonicalization, digest, bindings, epoch, and 60 s read freshness) using an
ephemeral RSA-2048 key and a fixed clock. This is local microbenchmark evidence
for the added context verification cost, not an end-to-end SLO claim.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import time
from statistics import median

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.policy_jcs import canonicalize
from app.policy_snapshot import PolicySnapshotVerifier, PolicySnapshotVerifierConfig

FIXED_NOW = 1_700_000_000.0
ORG_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
AGENT_ID = "12345678-1234-4abc-8def-1234567890ab"
KEY_ID = "policy-bench-v1"


def _claims() -> dict[str, object]:
    claims: dict[str, object] = {
        "contract_version": "policy-snapshot.v1",
        "authority": "AuthService",
        "org_id": ORG_ID,
        "subject_id": "user-1",
        "agent_id": AGENT_ID,
        "snapshot_id": "snapshot-bench",
        "epoch": 3,
        "permissions": 7,
        "issued_at": int(FIXED_NOW) - 1,
        "expires_at": int(FIXED_NOW) + 60,
        "digest": "",
    }
    claims["digest"] = hashlib.sha256(canonicalize(claims)).hexdigest()
    return claims


def _verifier_and_envelope() -> tuple[PolicySnapshotVerifier, dict[str, object]]:
    # nosemgrep: python.cryptography.security.insufficient-rsa-key-size.insufficient-rsa-key-size -- mirrors the generated 2048-bit v1 policy key; the verifier floor is 2048 and rejects weaker keys
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_pem = (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    payload = canonicalize(_claims())
    # nosemgrep: python.cryptography.cryptography-rsa-pkcs1-signature.cryptography-rsa-pkcs1-signature -- RS256 (PKCS#1 v1.5) is the required policy-snapshot algorithm; PSS is not accepted by the verifier and this is a benchmark fixture
    signature = key.sign(payload, padding.PKCS1v15(), hashes.SHA256())
    verifier = PolicySnapshotVerifier(
        {KEY_ID: public_pem},
        config=PolicySnapshotVerifierConfig(min_epoch=1),
        clock=lambda: FIXED_NOW,
    )
    envelope = {
        "algorithm": "RS256",
        "key_id": KEY_ID,
        "payload": payload,
        "signature": signature,
    }
    return verifier, envelope


def _percentile(samples: list[float], pct: float) -> float:
    """Nearest-rank percentile: the smallest sample covering ``pct`` of the run."""
    ordered = sorted(samples)
    rank = max(1, math.ceil(pct * len(ordered)))
    return ordered[min(len(ordered), rank) - 1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=1000)
    args = parser.parse_args()
    if args.iterations < 1:
        raise SystemExit("--iterations must be >= 1")
    verifier, envelope = _verifier_and_envelope()
    for _ in range(20):
        verifier.verify(envelope, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
    samples_ms: list[float] = []
    for _ in range(args.iterations):
        start = time.perf_counter()
        verifier.verify(envelope, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
        samples_ms.append((time.perf_counter() - start) * 1000.0)
    print(
        "policy_snapshot_verify_ms "
        f"iterations={args.iterations} "
        f"p50={_percentile(samples_ms, 0.50):.3f} "
        f"p95={_percentile(samples_ms, 0.95):.3f} "
        f"p99={_percentile(samples_ms, 0.99):.3f} "
        f"mean={sum(samples_ms) / len(samples_ms):.3f} "
        f"median={median(samples_ms):.3f}"
    )


if __name__ == "__main__":  # pragma: no cover - CLI entrypoint
    main()
