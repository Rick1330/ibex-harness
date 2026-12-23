package idempotency

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/Rick1330/ibex-harness/packages/canonicaljson"
)

// Contract is the request-idempotency-core.v1 contract ID shared with the
// Python adapter in packages/ibex_idempotency.
const Contract = "request-idempotency-core.v1"

// maxSafeInteger is the largest integer an IEEE-754 double represents exactly
// (the I-JSON range). Payload integers outside it are rejected instead of
// being rounded to a different value.
var maxSafeInteger = big.NewInt(1<<53 - 1)

// CanonicalRequestBytes returns the RFC 8785 canonical UTF-8 envelope used as
// the request digest input:
//
//	{"contract":..., "method":<UPPER>, "path":<route template>, "payload":...}
//
// path is the registered route template, never a caller-built string, so the
// operation scope is server-assigned. payload must be I-JSON: duplicate object
// names are rejected by the canonicalizer, and integers outside the exact
// double range are rejected here.
func CanonicalRequestBytes(method, path string, payload json.RawMessage) ([]byte, error) {
	if payload == nil {
		payload = json.RawMessage("null")
	}
	// encoding/json replaces invalid UTF-8 with U+FFFD while parsing instead of
	// failing, which would silently hash a different value than Python's strict
	// decoder rejects. The JCS contract requires valid UTF-8, so reject it here.
	if !utf8.Valid(payload) {
		return nil, fmt.Errorf("idempotency: payload is not valid UTF-8")
	}
	if err := validatePayloadNumbers(payload); err != nil {
		return nil, err
	}
	envelope, err := json.Marshal(struct {
		Contract string          `json:"contract"`
		Method   string          `json:"method"`
		Path     string          `json:"path"`
		Payload  json.RawMessage `json:"payload"`
	}{
		Contract: Contract,
		Method:   strings.ToUpper(method),
		Path:     path,
		Payload:  payload,
	})
	if err != nil {
		return nil, fmt.Errorf("idempotency: build fingerprint envelope: %w", err)
	}
	return canonicaljson.Canonicalize(envelope)
}

// FingerprintRequest returns the lowercase hex SHA-256 of the canonical
// request envelope.
func FingerprintRequest(method, path string, payload json.RawMessage) (Fingerprint, error) {
	canonical, err := CanonicalRequestBytes(method, path, payload)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(canonical)
	return Fingerprint(hex.EncodeToString(sum[:])), nil
}

// validatePayloadNumbers walks the raw payload and rejects numbers the JCS
// contract cannot carry without a lossy conversion. The canonicalizer formats
// from float64, so an integer that does not survive that conversion must fail
// before it is silently rounded.
func validatePayloadNumbers(payload []byte) error {
	decoder := json.NewDecoder(bytes.NewReader(payload))
	decoder.UseNumber()
	var walk func() error
	walk = func() error {
		token, err := decoder.Token()
		if err != nil {
			return fmt.Errorf("idempotency: payload is not valid JSON: %w", err)
		}
		switch value := token.(type) {
		case json.Delim:
			return walkContainer(decoder, value, walk)
		case json.Number:
			return validateNumber(value.String())
		default:
			return nil
		}
	}
	if err := walk(); err != nil {
		return err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return fmt.Errorf("idempotency: trailing data after payload")
	}
	return nil
}

func walkContainer(decoder *json.Decoder, open json.Delim, walk func() error) error {
	switch open {
	case '{':
		return walkObject(decoder, walk)
	case '[':
		return walkArray(decoder, walk)
	default:
		return fmt.Errorf("idempotency: unexpected JSON delimiter %q", open)
	}
}

func walkObject(decoder *json.Decoder, walk func() error) error {
	for decoder.More() {
		if _, err := decoder.Token(); err != nil { // the member name
			return fmt.Errorf("idempotency: payload is not valid JSON: %w", err)
		}
		if err := walk(); err != nil {
			return err
		}
	}
	return consumeClosing(decoder)
}

func walkArray(decoder *json.Decoder, walk func() error) error {
	for decoder.More() {
		if err := walk(); err != nil {
			return err
		}
	}
	return consumeClosing(decoder)
}

func consumeClosing(decoder *json.Decoder) error {
	if _, err := decoder.Token(); err != nil {
		return fmt.Errorf("idempotency: payload is not valid JSON: %w", err)
	}
	return nil
}

func validateNumber(raw string) error {
	parsed, err := strconv.ParseFloat(raw, 64)
	if err != nil {
		return fmt.Errorf("idempotency: number %q outside the IEEE-754 double range", raw)
	}
	if math.IsInf(parsed, 0) {
		return fmt.Errorf("idempotency: number %q outside the IEEE-754 double range", raw)
	}
	if math.IsNaN(parsed) {
		return fmt.Errorf("idempotency: number %q outside the IEEE-754 double range", raw)
	}
	if strings.ContainsAny(raw, ".eE") {
		return nil
	}
	integer, ok := new(big.Int).SetString(raw, 10)
	if !ok {
		return fmt.Errorf("idempotency: invalid integer %q", raw)
	}
	if new(big.Int).Abs(integer).Cmp(maxSafeInteger) > 0 {
		return fmt.Errorf("idempotency: integer %q outside the I-JSON exact range", raw)
	}
	return nil
}
