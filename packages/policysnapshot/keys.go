package policysnapshot

import (
	"crypto/rsa"
	"crypto/x509"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"sort"
	"strings"
)

// MaxKeyIDLength bounds configured, issued, and accepted policy-signing key ids.
const MaxKeyIDLength = 128

// KeySet is an authority-owned set of policy-signing public keys, keyed by
// key_id. Rotation publishes a new key id before issuing with it and keeps the
// previous key until the maximum accepted snapshot age plus clock skew has
// passed.
type KeySet struct {
	keys map[string]*rsa.PublicKey
}

// NewKeySet builds a key set from parsed public keys. It rejects empty ids,
// duplicate normalized ids, nil keys, RSA keys under minRSAKeyBits, and an
// empty set.
func NewKeySet(keys map[string]*rsa.PublicKey) (KeySet, error) {
	if len(keys) == 0 {
		return KeySet{}, fmt.Errorf("policysnapshot: empty key set")
	}
	out := make(map[string]*rsa.PublicKey, len(keys))
	for id, key := range keys {
		if err := addKey(out, id, key); err != nil {
			return KeySet{}, err
		}
	}
	return KeySet{keys: out}, nil
}

func addKey(out map[string]*rsa.PublicKey, id string, key *rsa.PublicKey) error {
	trimmed := strings.TrimSpace(id)
	if trimmed == "" {
		return fmt.Errorf("policysnapshot: empty key id")
	}
	if len(trimmed) > MaxKeyIDLength {
		return fmt.Errorf("policysnapshot: key id exceeds %d bytes", MaxKeyIDLength)
	}
	if _, exists := out[trimmed]; exists {
		return fmt.Errorf("policysnapshot: duplicate key id %q", trimmed)
	}
	if key == nil {
		return fmt.Errorf("policysnapshot: nil public key for %q", trimmed)
	}
	if err := requireMinRSAKeyBits(key); err != nil {
		return err
	}
	out[trimmed] = key
	return nil
}

// ParseKeySetJSON parses a JSON object of key_id -> PEM-encoded RSA public key.
// The raw value comes from configuration, never from a caller. Exact duplicate
// object property names are rejected rather than silently taking the last.
func ParseKeySetJSON(raw string) (KeySet, error) {
	if strings.TrimSpace(raw) == "" {
		return KeySet{}, fmt.Errorf("policysnapshot: empty key set JSON")
	}
	decoded, err := decodeKeySetObject(raw)
	if err != nil {
		return KeySet{}, err
	}
	keys := make(map[string]*rsa.PublicKey, len(decoded))
	for id, pemData := range decoded {
		key, err := ParsePublicKeyPEM(pemData)
		if err != nil {
			return KeySet{}, fmt.Errorf("policysnapshot: key %q: %w", strings.TrimSpace(id), err)
		}
		keys[id] = key
	}
	return NewKeySet(keys)
}

func decodeKeySetObject(raw string) (map[string]string, error) {
	dec := json.NewDecoder(strings.NewReader(raw))
	if err := expectJSONObjectStart(dec); err != nil {
		return nil, err
	}
	decoded := make(map[string]string)
	for dec.More() {
		if err := decodeKeySetEntry(dec, decoded); err != nil {
			return nil, err
		}
	}
	if err := expectJSONObjectEnd(dec); err != nil {
		return nil, err
	}
	return decoded, nil
}

func expectJSONObjectStart(dec *json.Decoder) error {
	tok, err := dec.Token()
	if err != nil {
		return fmt.Errorf("policysnapshot: key set JSON: %w", err)
	}
	if tok != json.Delim('{') {
		return fmt.Errorf("policysnapshot: key set JSON: expected object")
	}
	return nil
}

func decodeKeySetEntry(dec *json.Decoder, decoded map[string]string) error {
	keyTok, err := dec.Token()
	if err != nil {
		return fmt.Errorf("policysnapshot: key set JSON: %w", err)
	}
	id, ok := keyTok.(string)
	if !ok {
		return fmt.Errorf("policysnapshot: key set JSON: expected string key")
	}
	if _, exists := decoded[id]; exists {
		return fmt.Errorf("policysnapshot: duplicate key id %q", id)
	}
	var pemData string
	if err := dec.Decode(&pemData); err != nil {
		return fmt.Errorf("policysnapshot: key set JSON: %w", err)
	}
	decoded[id] = pemData
	return nil
}

func expectJSONObjectEnd(dec *json.Decoder) error {
	if _, err := dec.Token(); err != nil {
		return fmt.Errorf("policysnapshot: key set JSON: %w", err)
	}
	if _, err := dec.Token(); err != io.EOF {
		if err != nil {
			return fmt.Errorf("policysnapshot: key set JSON: %w", err)
		}
		return fmt.Errorf("policysnapshot: key set JSON: trailing data")
	}
	return nil
}

// ParsePublicKeyPEM parses one PEM block holding an RSA public key (PKIX) or
// certificate. RSA keys under minRSAKeyBits are rejected.
func ParsePublicKeyPEM(pemData string) (*rsa.PublicKey, error) {
	block, _ := pem.Decode([]byte(pemData))
	if block == nil {
		return nil, fmt.Errorf("policysnapshot: invalid public key pem")
	}
	if pub, err := x509.ParsePKIXPublicKey(block.Bytes); err == nil {
		rsaPub, ok := pub.(*rsa.PublicKey)
		if !ok {
			return nil, fmt.Errorf("policysnapshot: not an RSA public key")
		}
		if err := requireMinRSAKeyBits(rsaPub); err != nil {
			return nil, err
		}
		return rsaPub, nil
	}
	cert, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		return nil, fmt.Errorf("policysnapshot: parse public key: %w", err)
	}
	rsaPub, ok := cert.PublicKey.(*rsa.PublicKey)
	if !ok {
		return nil, fmt.Errorf("policysnapshot: certificate does not hold an RSA key")
	}
	if err := requireMinRSAKeyBits(rsaPub); err != nil {
		return nil, err
	}
	return rsaPub, nil
}

func requireMinRSAKeyBits(key *rsa.PublicKey) error {
	if key.N == nil || key.N.BitLen() < minRSAKeyBits {
		return fmt.Errorf("policysnapshot: public key must be >= %d bits", minRSAKeyBits)
	}
	return nil
}

// Lookup returns the public key for key_id.
func (k KeySet) Lookup(keyID string) (*rsa.PublicKey, bool) {
	key, ok := k.keys[keyID]
	return key, ok
}

// KeyIDs returns the sorted key ids for diagnostics (never log key material).
func (k KeySet) KeyIDs() []string {
	ids := make([]string, 0, len(k.keys))
	for id := range k.keys {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

func parsePrivateKeyPEM(pemData string) (*rsa.PrivateKey, error) {
	block, _ := pem.Decode([]byte(pemData))
	if block == nil {
		return nil, fmt.Errorf("policysnapshot: invalid private key pem")
	}
	if key, err := x509.ParsePKCS1PrivateKey(block.Bytes); err == nil {
		return key, nil
	}
	parsed, err := x509.ParsePKCS8PrivateKey(block.Bytes)
	if err != nil {
		return nil, fmt.Errorf("policysnapshot: parse private key: %w", err)
	}
	key, ok := parsed.(*rsa.PrivateKey)
	if !ok {
		return nil, fmt.Errorf("policysnapshot: not an RSA private key")
	}
	return key, nil
}
