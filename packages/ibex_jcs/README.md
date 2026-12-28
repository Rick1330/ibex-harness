# ibex-jcs

Zero-dependency RFC 8785 (JSON Canonicalization Scheme, JCS) encoder for IBEX
Python services. It emits the same canonical UTF-8 bytes as the Go
canonicalizer in `packages/canonicaljson`, so digests computed over canonical
JSON match across runtimes.

## API

- `canonicalize_json(value) -> bytes` — RFC 8785 canonical UTF-8 encoding of an
  I-JSON value (objects with string keys, arrays, strings, finite doubles,
  integers within `±(2**53 - 1)`, booleans, `null`). Raises
  `CanonicalizationError` for anything outside that domain (lone surrogates,
  non-finite numbers, unsafe integers, non-string keys, unsupported types,
  excessive nesting).
- `CanonicalizationError` — `ValueError` subclass raised for values outside the
  domain.
- `MAX_SAFE_INTEGER` — `(1 << 53) - 1`, the largest I-JSON exact integer.

Object keys are sorted by UTF-16 code units per RFC 8785 §3.2.3. This package
is an encoder only; strict raw-JSON parsing (duplicate key rejection) belongs
to the caller.

## Contract vectors

The unit tests validate the encoder against
`engineering/architecture-v2/contracts/jcs-test-vectors.json`, the shared
golden vectors consumed by both the Python and Go implementations.

## Dependencies

None at runtime (Python >= 3.12, standard library only). `ibex-idempotency`
depends on this package and re-exports its API through a compatibility shim.
