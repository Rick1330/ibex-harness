package policysnapshot

import (
	"bytes"
	"crypto"
	"crypto/rsa"
	"encoding/json"
	"fmt"
	"time"

	"github.com/Rick1330/ibex-harness/packages/canonicaljson"
)

// VerifierConfig configures snapshot verification.
type VerifierConfig struct {
	// Keys is the authority-owned policy-signing key set.
	Keys KeySet
	// MinEpoch rejects snapshots below the accepted effective epoch. Zero
	// accepts any structurally valid epoch.
	MinEpoch int64
	// RevokedKeyIDs explicitly rejects signing key ids even when they remain in
	// Keys during rotation. Entries are trimmed and deduplicated.
	RevokedKeyIDs []string
	// Clock is injectable for deterministic tests.
	Clock func() time.Time
}

// Verifier validates signed snapshots against the authority key set.
type Verifier struct {
	keys     KeySet
	revoked  map[string]struct{}
	minEpoch int64
	clock    func() time.Time
}

// NewVerifier validates the key set and configuration.
func NewVerifier(cfg VerifierConfig) (*Verifier, error) {
	if len(cfg.Keys.keys) == 0 {
		return nil, fmt.Errorf("policysnapshot: verifier requires at least one key")
	}
	if cfg.MinEpoch < 0 {
		return nil, fmt.Errorf("policysnapshot: min epoch must be >= 0")
	}
	revoked, err := normalizeRevokedKeyIDs(cfg.RevokedKeyIDs)
	if err != nil {
		return nil, err
	}
	clock := cfg.Clock
	if clock == nil {
		clock = func() time.Time { return time.Now().UTC() }
	}
	return &Verifier{
		keys: cfg.Keys, revoked: revoked, minEpoch: cfg.MinEpoch, clock: clock,
	}, nil
}

func normalizeRevokedKeyIDs(raw []string) (map[string]struct{}, error) {
	revoked := make(map[string]struct{}, len(raw))
	for _, entry := range raw {
		keyID, err := resolveKeyID(entry)
		if err != nil {
			return nil, err
		}
		revoked[keyID] = struct{}{}
	}
	return revoked, nil
}

// VerifyParams scopes verification to the request being authorized.
type VerifyParams struct {
	Envelope Envelope
	// ExpectedOrgID is the server-derived org for this request. Required.
	ExpectedOrgID string
	// ExpectedAgentID binds the selected agent; empty skips the binding check.
	ExpectedAgentID string
	// ExpectedSubjectID binds the attested subject (empty skips the check, same
	// convention as ExpectedAgentID; callers that require binding must supply a
	// non-empty value).
	ExpectedSubjectID string
	// Class applies the accepted maximum-age bound.
	Class Class
}

// Verify fail-closed validates envelope, digest, signature, bindings, epoch,
// and freshness, returning the attested claims on success.
func (v *Verifier) Verify(p VerifyParams) (Claims, error) {
	key, err := v.verifyEnvelopeStructure(p.Envelope)
	if err != nil {
		return Claims{}, err
	}
	claims, err := verifyClaimsPayload(p.Envelope.Payload)
	if err != nil {
		return Claims{}, err
	}
	if err := verifySignature(key, p.Envelope.Payload, p.Envelope.Signature); err != nil {
		return Claims{}, err
	}
	if err := v.verifyAuthorityAndTime(claims, p); err != nil {
		return Claims{}, err
	}
	return claims, nil
}

func requireEnvelopeKeyID(keyID string) error {
	if keyID == "" {
		return fmt.Errorf("%w: invalid key id", ErrMalformed)
	}
	if len(keyID) > MaxKeyIDLength {
		return fmt.Errorf("%w: invalid key id", ErrMalformed)
	}
	return nil
}

func (v *Verifier) verifyEnvelopeStructure(env Envelope) (*rsa.PublicKey, error) {
	if env.Algorithm != AlgorithmRS256 {
		return nil, fmt.Errorf("%w: unsupported algorithm", ErrMalformed)
	}
	if err := requireEnvelopeKeyID(env.KeyID); err != nil {
		return nil, err
	}
	if len(env.Payload) == 0 || len(env.Payload) > maxPayloadBytes {
		return nil, fmt.Errorf("%w: invalid payload", ErrMalformed)
	}
	if len(env.Signature) == 0 {
		return nil, fmt.Errorf("%w: invalid signature", ErrMalformed)
	}
	if _, revoked := v.revoked[env.KeyID]; revoked {
		return nil, fmt.Errorf("%w: key_id %q", ErrKeyRevoked, env.KeyID)
	}
	key, ok := v.keys.Lookup(env.KeyID)
	if !ok {
		return nil, fmt.Errorf("%w: key_id %q", ErrKeyUnknown, env.KeyID)
	}
	return key, nil
}

func verifyClaimsPayload(payload []byte) (Claims, error) {
	canonical, err := canonicaljson.Canonicalize(payload)
	if err != nil {
		return Claims{}, fmt.Errorf("%w: %v", ErrMalformed, err)
	}
	if !bytes.Equal(canonical, payload) {
		return Claims{}, fmt.Errorf("%w: payload is not canonical", ErrMalformed)
	}
	var claims Claims
	if err := json.Unmarshal(payload, &claims); err != nil {
		return Claims{}, fmt.Errorf("%w: parse claims: %v", ErrMalformed, err)
	}
	if err := claims.validateStructure(); err != nil {
		return Claims{}, err
	}
	return claims, nil
}

func verifySignature(key *rsa.PublicKey, payload, signature []byte) error {
	// RS256 uses PKCS#1 v1.5 signature padding (decision record 21 §2.1).
	if err := rsa.VerifyPKCS1v15(key, crypto.SHA256, sha256Sum(payload), signature); err != nil { //NOSONAR go:S5542 RS256 requires PKCS#1 v1.5 signature padding
		return fmt.Errorf("%w: %v", ErrSignatureInvalid, err)
	}
	return nil
}

func verifyScopeBindings(claims Claims, p VerifyParams) error {
	if p.ExpectedOrgID == "" || claims.OrgID != p.ExpectedOrgID {
		return fmt.Errorf("%w", ErrOrgMismatch)
	}
	if p.ExpectedAgentID != "" && claims.AgentID != p.ExpectedAgentID {
		return fmt.Errorf("%w", ErrAgentMismatch)
	}
	if p.ExpectedSubjectID != "" && claims.SubjectID != p.ExpectedSubjectID {
		return fmt.Errorf("%w", ErrSubjectMismatch)
	}
	return nil
}

func (v *Verifier) verifyAuthorityAndTime(claims Claims, p VerifyParams) error {
	if err := verifyScopeBindings(claims, p); err != nil {
		return err
	}
	if err := verifyClaimDigest(claims); err != nil {
		return err
	}
	if claims.Epoch < v.minEpoch {
		return fmt.Errorf("%w: epoch below minimum", ErrExpired)
	}
	return v.verifyFreshness(claims, p.Class)
}

func verifyClaimDigest(claims Claims) error {
	expected, err := claims.computeDigest()
	if err != nil {
		return err
	}
	if claims.Digest != expected {
		return fmt.Errorf("%w: digest mismatch", ErrSignatureInvalid)
	}
	return nil
}

func (v *Verifier) verifyFreshness(claims Claims, class Class) error {
	now := v.clock().UTC()
	issued := time.Unix(claims.IssuedAt, 0).UTC()
	expires := time.Unix(claims.ExpiresAt, 0).UTC()
	if issued.After(now.Add(ClockSkew)) {
		return fmt.Errorf("%w: issued in the future", ErrExpired)
	}
	if now.Sub(issued) > class.MaxAge()+ClockSkew {
		return fmt.Errorf("%w: age exceeds class bound", ErrExpired)
	}
	if now.After(expires.Add(ClockSkew)) {
		return fmt.Errorf("%w: past expiry", ErrExpired)
	}
	return nil
}
