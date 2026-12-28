# Canonical Evidence Serialization

**Status:** Contract draft for G0 review.

Evidence digests are computed over the exact UTF-8 bytes produced by a JSON Canonicalization Scheme (JCS) implementation compatible with RFC 8785. Producers must canonicalize before hashing; consumers must recompute from the decoded semantic value and compare bytes/digest.

## Rules

- Objects are serialized with lexicographically sorted property names using the JCS UTF-16 ordering rule.
- No insignificant whitespace is emitted.
- Strings use JSON escaping; Unicode characters are emitted as UTF-8 unless JSON escaping is required by the JSON grammar.
- Numbers use ECMAScript-compatible shortest round-trip serialization; negative zero is `0`.
- Arrays preserve order.
- No duplicate object names are accepted.
- The canonical output is UTF-8 JSON followed by no implicit newline.
- Hash algorithm is SHA-256 over the canonical UTF-8 bytes; the transport representation is lowercase hexadecimal.

The repository must use a reviewed library implementation rather than a hand-rolled serializer. The vectors below are contract fixtures, not an implementation claim.

## Request-idempotency application (`request-idempotency-core.v1`)

The shared idempotency ledger applies the same rules to one request envelope:

```text
{"contract":"request-idempotency-core.v1","method":"POST","path":"/v1/memories","payload":{...}}
```

`path` is the registered route template, never a caller-built string, so the operation scope is server-assigned. Cross-language vectors live in `request-idempotency-core-v1-vectors.json` and run in `packages/idempotency/fingerprint_test.go` and `infra/tests/idempotency-conformance/`.

The Go side uses the reviewed `packages/canonicaljson` implementation. The shared Python encoder lives in `packages/ibex_jcs/src/ibex_jcs/jcs.py` (zero third-party dependencies); `packages/ibex_idempotency/src/ibex_idempotency/jcs.py` is a compatibility re-export shim; `services/context/app/policy_jcs.py` keeps its strict parser/normalizer and delegates encoding to `ibex_jcs`; and `services/mcp-operator/app/policy_jcs.py` re-exports `ibex_jcs`. It is not trusted on its own, because every accepted vector is byte-compared against the Go canonicalizer's output. Payloads are I-JSON: integers outside `±(2^53-1)`, non-finite numbers, and lone surrogates are rejected rather than rounded. Nesting depth is implementation-bounded (Python fails closed around a few hundred levels, Go accepts up to about 10,000): a deep document is rejected, never hashed with different bytes. Raw client-controlled forwarded JSON (`tools`, `tool_choice`, message `tool_calls`) in the proxy chat fingerprint is bound by SHA-256 of its compacted bytes rather than canonicalized: `json.Marshal` removes insignificant whitespace first (so a reformatted retry does not become a false conflict), and the canonicalizer's key sort is quadratic in an object's key count.
