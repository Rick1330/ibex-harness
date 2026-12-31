package policysnapshot

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/rsa"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"math/big"
	"strings"
	"testing"
	"time"
)

// Static throwaway 1024-bit RSA fixtures: they must be rejected by the RSA
// floor and are never used for signing.
const weakPublicKeyPEM1024 = `-----BEGIN PUBLIC KEY-----
MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDeHThqegKMIOokjuOfBlVDd9+U
7gR4P5hxmFzy/Q53J0wTto4Vt1RrVpKGDeeuWH9mQJ3oFpt2FmpJBxMRK2pzslzI
J3EJ773R2VFD93lXTIHM48LsD45LFGEaHED1hQS2+2jUVQ/1o60I8yNm+nzAQ/Lt
Dg+xR7N8AZHJ2vzGmQIDAQAB
-----END PUBLIC KEY-----
`

const weakCertPEM1024 = `-----BEGIN CERTIFICATE-----
MIIBqjCCAROgAwIBAgIBAzANBgkqhkiG9w0BAQsFADAbMRkwFwYDVQQDDBBpYmV4
LXBvbGljeS13ZWFrMB4XDTI2MDEwMTAwMDAwMFoXDTI3MDEwMTAwMDAwMFowGzEZ
MBcGA1UEAwwQaWJleC1wb2xpY3ktd2VhazCBnzANBgkqhkiG9w0BAQEFAAOBjQAw
gYkCgYEA3h04anoCjCDqJI7jnwZVQ3fflO4EeD+YcZhc8v0OdydME7aOFbdUa1aS
hg3nrlh/ZkCd6BabdhZqSQcTEStqc7JcyCdxCe+90dlRQ/d5V0yBzOPC7A+OSxRh
GhxA9YUEtvto1FUP9aOtCPMjZvp8wEPy7Q4PsUezfAGRydr8xpkCAwEAATANBgkq
hkiG9w0BAQsFAAOBgQCLSQK0HRTA6qIaeTH4ahU0ODclcfprBUjXaaO7f7obbKYl
UsDvBge8E4aruxV8MbEhtKgz9JP1IE5oxL1EFpeDuJLZU8Se3eBimo2DUnwGcEuS
AoUMBSIMggbHCaPuWQQw4xEdn8YyilDAXvEi/ggWuwe1tmI8MHpzH7nuJZ0nFg==
-----END CERTIFICATE-----
`

func TestNewIssuerValidation(t *testing.T) {
	key := mustRSAPrivate(t)
	validPEM := mustPrivatePEM(t, key)

	cases := []struct {
		name string
		cfg  IssuerConfig
	}{
		{"empty pem", IssuerConfig{KeyID: "v1", Epoch: 1}},
		{"invalid pem", IssuerConfig{PrivateKeyPEM: "not-a-pem", KeyID: "v1", Epoch: 1}},
		{"empty key id", IssuerConfig{PrivateKeyPEM: validPEM, Epoch: 1}},
		{"overlong key id", IssuerConfig{PrivateKeyPEM: validPEM, KeyID: strings.Repeat("k", MaxKeyIDLength+1), Epoch: 1}},
		{"zero epoch", IssuerConfig{PrivateKeyPEM: validPEM, KeyID: "v1"}},
		{"unknown authority", IssuerConfig{PrivateKeyPEM: validPEM, KeyID: "v1", Epoch: 1, Authority: "rogue"}},
		{"sub-second ttl", IssuerConfig{PrivateKeyPEM: validPEM, KeyID: "v1", Epoch: 1, TTL: 500 * time.Millisecond}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := NewIssuer(tc.cfg); err == nil {
				t.Fatal("NewIssuer accepted invalid config")
			}
		})
	}

	issuer, err := NewIssuer(IssuerConfig{PrivateKeyPEM: validPEM, KeyID: "v1", Epoch: 2})
	if err != nil {
		t.Fatalf("valid config: %v", err)
	}
	if issuer.KeyID() != "v1" || issuer.Epoch() != 2 {
		t.Fatalf("key_id/epoch = %q/%d", issuer.KeyID(), issuer.Epoch())
	}
}

func TestNewIssuerRejectsWeakKey(t *testing.T) {
	// The undersized key is a throwaway fixture that must be rejected; it is
	// never used for real signing.
	weak, err := rsa.GenerateKey(rand.Reader, 1024) // nosemgrep -- throwaway fixture asserting weak keys are rejected
	if err != nil {
		t.Fatal(err)
	}
	weakPEM := string(pem.EncodeToMemory(&pem.Block{
		Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(weak),
	}))
	if _, err := NewIssuer(IssuerConfig{PrivateKeyPEM: weakPEM, KeyID: "v1", Epoch: 1}); err == nil {
		t.Fatal("NewIssuer accepted a 1024-bit key")
	}
}

func TestNewIssuerAcceptsPKCS8(t *testing.T) {
	key := mustRSAPrivate(t)
	der, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatal(err)
	}
	pkcs8 := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}))
	if _, err := NewIssuer(IssuerConfig{PrivateKeyPEM: pkcs8, KeyID: "v1", Epoch: 1}); err != nil {
		t.Fatalf("PKCS#8 key rejected: %v", err)
	}
}

func TestIssueValidation(t *testing.T) {
	key := mustRSAPrivate(t)
	issuer := mustIssuer(t, key, testIssuerOpts{now: baseTime})

	cases := []struct {
		name   string
		params IssueParams
	}{
		{"missing org", IssueParams{SubjectID: "user-1", Permissions: 1}},
		{"missing subject", IssueParams{OrgID: "org-1", Permissions: 1}},
		{"negative permissions", IssueParams{OrgID: "org-1", SubjectID: "user-1", Permissions: -1}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := issuer.Issue(tc.params); err == nil {
				t.Fatal("Issue accepted invalid params")
			}
		})
	}
}

func TestIssueWithDefaultClockUsesWallTime(t *testing.T) {
	key := mustRSAPrivate(t)
	issuer, err := NewIssuer(IssuerConfig{
		PrivateKeyPEM: mustPrivatePEM(t, key), KeyID: "v1", Epoch: 1,
	})
	if err != nil {
		t.Fatalf("NewIssuer: %v", err)
	}
	before := time.Now().UTC().Unix()
	envelope, err := issuer.Issue(IssueParams{OrgID: "org-1", SubjectID: "user-1", Permissions: 1})
	if err != nil {
		t.Fatalf("Issue: %v", err)
	}
	var claims Claims
	if err := json.Unmarshal(envelope.Payload, &claims); err != nil {
		t.Fatalf("unmarshal claims: %v", err)
	}
	after := time.Now().UTC().Unix()
	if claims.IssuedAt < before || claims.IssuedAt > after {
		t.Fatalf("issued_at = %d not within [%d, %d]", claims.IssuedAt, before, after)
	}
}

func TestParseKeySetJSONRejectsInvalid(t *testing.T) {
	key := mustRSAPrivate(t)
	pubPEM := mustPublicPEM(t, key)
	validRaw, err := json.Marshal(map[string]string{"v1": pubPEM})
	if err != nil {
		t.Fatal(err)
	}
	dupTrimmed, err := json.Marshal(map[string]string{"v1": pubPEM, " v1 ": pubPEM})
	if err != nil {
		t.Fatal(err)
	}
	pubJSON, err := json.Marshal(pubPEM)
	if err != nil {
		t.Fatal(err)
	}
	dupRaw := `{"v1":` + string(pubJSON) + `,"v1":` + string(pubJSON) + `}`
	emptyID := `{"":"` + strings.ReplaceAll(pubPEM, "\n", `\n`) + `"}`
	truncatedRaw := strings.TrimSuffix(string(validRaw), "}")
	wrongCloseRaw := strings.TrimSuffix(string(validRaw), "}") + "]"
	trailingMalformedRaw := string(validRaw) + " x"

	cases := []struct {
		name string
		raw  string
	}{
		{"empty", ""},
		{"not json", "{"},
		{"empty object", "{}"},
		{"bad pem", `{"v1":"not-a-pem"}`},
		{"empty id", emptyID},
		{"array", `[]`},
		{"string", `"x"`},
		{"null", `null`},
		{"trailing object", string(validRaw) + " {}"},
		{"trailing number", string(validRaw) + " 1"},
		{"duplicate trimmed ids", string(dupTrimmed)},
		{"duplicate raw properties", dupRaw},
		{"leading delimiter", `}`},
		{"non-string key", `{1:2}`},
		{"non-string value", `{"v1": 5}`},
		{"truncated object", truncatedRaw},
		{"wrong closing delimiter", wrongCloseRaw},
		{"trailing malformed token", trailingMalformedRaw},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			set, err := ParseKeySetJSON(tc.raw)
			if err == nil {
				t.Fatal("ParseKeySetJSON accepted invalid input")
			}
			if len(set.KeyIDs()) != 0 {
				t.Fatalf("ParseKeySetJSON returned keys alongside error: %v", set.KeyIDs())
			}
		})
	}
}

func TestParseKeySetJSONAcceptsValid(t *testing.T) {
	v1PEM := mustPublicPEM(t, mustRSAPrivate(t))
	v2PEM := mustPublicPEM(t, mustRSAPrivate(t))
	cases := []struct {
		name string
		keys map[string]string
		want []string
	}{
		{"single key", map[string]string{"v1": v1PEM}, []string{"v1"}},
		{"trimmed single id", map[string]string{" v1 ": v1PEM}, []string{"v1"}},
		{"multiple keys", map[string]string{"v1": v1PEM, "v2": v2PEM}, []string{"v1", "v2"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			set := mustParseKeySetJSON(t, tc.keys)
			assertKeySetKeyIDs(t, set, tc.want)
			for _, id := range tc.want {
				requireKeyLookup(t, set, id)
			}
		})
	}
}

func mustParseKeySetJSON(t *testing.T, keys map[string]string) KeySet {
	t.Helper()
	raw, err := json.Marshal(keys)
	if err != nil {
		t.Fatal(err)
	}
	set, err := ParseKeySetJSON(string(raw))
	if err != nil {
		t.Fatalf("valid key set: %v", err)
	}
	return set
}

func requireKeyLookup(t *testing.T, set KeySet, id string) {
	t.Helper()
	if _, ok := set.Lookup(id); !ok {
		t.Fatalf("Lookup(%q) missing from key set", id)
	}
}

func assertKeySetKeyIDs(t *testing.T, set KeySet, want []string) {
	t.Helper()
	got := set.KeyIDs()
	if len(got) != len(want) {
		t.Fatalf("key ids = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("key ids = %v, want %v", got, want)
		}
	}
}

func TestParseKeySetJSONCertificate(t *testing.T) {
	key := mustRSAPrivate(t)
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1),
		Subject:      pkix.Name{CommonName: "ibex-policy"},
		NotBefore:    baseTime.Add(-time.Hour),
		NotAfter:     baseTime.Add(time.Hour),
	}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	certPEM := string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
	raw, err := json.Marshal(map[string]string{"v1": certPEM})
	if err != nil {
		t.Fatal(err)
	}
	set, err := ParseKeySetJSON(string(raw))
	if err != nil {
		t.Fatalf("certificate key set: %v", err)
	}
	if _, ok := set.Lookup("v1"); !ok {
		t.Fatal("certificate key not found")
	}
}

func TestNewKeySetRejectsInvalid(t *testing.T) {
	key := mustRSAPrivate(t)
	cases := []struct {
		name string
		keys map[string]*rsa.PublicKey
	}{
		{"nil map", nil},
		{"empty id", map[string]*rsa.PublicKey{"": &key.PublicKey}},
		{"nil key", map[string]*rsa.PublicKey{"v1": nil}},
		{"nil modulus", map[string]*rsa.PublicKey{"v1": {}}},
		{"overlong id", map[string]*rsa.PublicKey{
			strings.Repeat("k", MaxKeyIDLength+1): &key.PublicKey,
		}},
		{"duplicate trimmed ids", map[string]*rsa.PublicKey{
			"v1":     &key.PublicKey,
			" v1 ":   &key.PublicKey,
			"\tv2\n": &key.PublicKey,
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := NewKeySet(tc.keys); err == nil {
				t.Fatal("NewKeySet accepted invalid key set")
			}
		})
	}
}

func TestNewKeySetTrimsKeyID(t *testing.T) {
	key := mustRSAPrivate(t)
	set, err := NewKeySet(map[string]*rsa.PublicKey{" v1 ": &key.PublicKey})
	if err != nil {
		t.Fatalf("NewKeySet rejected a single trimmed id: %v", err)
	}
	if _, ok := set.Lookup("v1"); !ok {
		t.Fatal("v1 not found after trimming")
	}
}

// decodeWeakPublicKey1024 decodes the static 1024-bit PKIX public key fixture.
func decodeWeakPublicKey1024(t *testing.T) *rsa.PublicKey {
	t.Helper()
	block, _ := pem.Decode([]byte(weakPublicKeyPEM1024))
	if block == nil {
		t.Fatal("failed to decode weak public key PEM fixture")
	}
	parsed, err := x509.ParsePKIXPublicKey(block.Bytes)
	if err != nil {
		t.Fatalf("failed to parse weak public key fixture: %v", err)
	}
	key, ok := parsed.(*rsa.PublicKey)
	if !ok {
		t.Fatal("weak public key fixture is not an RSA key")
	}
	return key
}

func TestNewKeySetRejectsWeakKey(t *testing.T) {
	// Static throwaway 1024-bit fixture: asserts the verifier-side RSA floor.
	weakKey := decodeWeakPublicKey1024(t)
	if _, err := NewKeySet(map[string]*rsa.PublicKey{"v1": weakKey}); err == nil {
		t.Fatal("NewKeySet accepted a 1024-bit key")
	}
}

func TestParsePublicKeyPEMAcceptsStrongKey(t *testing.T) {
	if _, err := ParsePublicKeyPEM(mustPublicPEM(t, mustRSAPrivate(t))); err != nil {
		t.Fatalf("ParsePublicKeyPEM rejected a 2048-bit key: %v", err)
	}
}

func TestParsePublicKeyPEMRejectsWeakPKIX(t *testing.T) {
	key, err := ParsePublicKeyPEM(weakPublicKeyPEM1024)
	if err == nil {
		t.Fatal("ParsePublicKeyPEM accepted a 1024-bit PKIX public key")
	}
	if key != nil {
		t.Fatal("ParsePublicKeyPEM returned a non-nil key alongside the weak-key error")
	}
}

func TestParsePublicKeyPEMRejectsWeakCertificate(t *testing.T) {
	certKey, err := ParsePublicKeyPEM(weakCertPEM1024)
	if err == nil {
		t.Fatal("ParsePublicKeyPEM accepted a 1024-bit certificate key")
	}
	if certKey != nil {
		t.Fatal("ParsePublicKeyPEM returned a non-nil key alongside the weak certificate error")
	}
}

func TestParseKeySetJSONRejectsWeakKey(t *testing.T) {
	cases := []struct {
		name string
		pem  string
	}{
		{"pkix", weakPublicKeyPEM1024},
		{"certificate", weakCertPEM1024},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			raw, err := json.Marshal(map[string]string{"v1": tc.pem})
			if err != nil {
				t.Fatal(err)
			}
			if _, err := ParseKeySetJSON(string(raw)); err == nil {
				t.Fatal("ParseKeySetJSON accepted a 1024-bit public key")
			}
		})
	}
}

func TestNewVerifierValidation(t *testing.T) {
	if _, err := NewVerifier(VerifierConfig{}); err == nil {
		t.Fatal("NewVerifier accepted empty key set")
	}
	key := mustRSAPrivate(t)
	if _, err := NewVerifier(VerifierConfig{
		Keys: keySetFrom(t, key, testKeyID), MinEpoch: -1,
	}); err == nil {
		t.Fatal("NewVerifier accepted negative min epoch")
	}
	if _, err := NewVerifier(VerifierConfig{
		Keys: keySetFrom(t, key, testKeyID), RevokedKeyIDs: []string{" "},
	}); err == nil {
		t.Fatal("NewVerifier accepted whitespace-only revoked key id")
	}
	if _, err := NewVerifier(VerifierConfig{
		Keys: keySetFrom(t, key, testKeyID), RevokedKeyIDs: []string{"v1", ""},
	}); err == nil {
		t.Fatal("NewVerifier accepted empty revoked key id")
	}
	verifier, err := NewVerifier(VerifierConfig{Keys: keySetFrom(t, key, testKeyID)})
	if err != nil {
		t.Fatalf("NewVerifier with default clock: %v", err)
	}
	if verifier == nil {
		t.Fatal("NewVerifier returned nil")
	}
}

func TestNewVerifierRevokedKeyIDsNormalized(t *testing.T) {
	key := mustRSAPrivate(t)
	verifier, err := NewVerifier(VerifierConfig{
		Keys:          keySetFrom(t, key, testKeyID),
		RevokedKeyIDs: []string{" v1 ", "v1", "\tv2\n"},
	})
	if err != nil {
		t.Fatalf("NewVerifier: %v", err)
	}
	if len(verifier.revoked) != 2 {
		t.Fatalf("revoked ids = %v, want 2 deduplicated ids", verifier.revoked)
	}
	for _, id := range []string{"v1", "v2"} {
		if _, ok := verifier.revoked[id]; !ok {
			t.Fatalf("revoked ids = %v, missing %q", verifier.revoked, id)
		}
	}
}

func TestVerifyWithDefaultClockUsesWallTime(t *testing.T) {
	key := mustRSAPrivate(t)
	issuer := mustIssuer(t, key, testIssuerOpts{now: time.Now().UTC().Add(-5 * time.Second)})
	envelope := mustIssue(t, issuer, "org-1", "agent-1")
	verifier, err := NewVerifier(VerifierConfig{Keys: keySetFrom(t, key, testKeyID)})
	if err != nil {
		t.Fatal(err)
	}
	claims, err := verifier.Verify(VerifyParams{
		Envelope: envelope, ExpectedOrgID: "org-1", ExpectedAgentID: "agent-1", Class: ClassMutation,
	})
	if err != nil {
		t.Fatalf("default-clock verify: %v", err)
	}
	if claims.OrgID != "org-1" {
		t.Fatalf("org = %q, want org-1", claims.OrgID)
	}
}

func TestParsePublicKeyPEMRejectsUndecodableBlock(t *testing.T) {
	pemData := string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: []byte("not a key")}))
	if _, err := ParsePublicKeyPEM(pemData); err == nil {
		t.Fatal("ParsePublicKeyPEM accepted a non-key PEM block")
	}
}

func TestParsePublicKeyPEMRejectsNonRSA(t *testing.T) {
	ecKey, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	der, err := x509.MarshalPKIXPublicKey(&ecKey.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	ecPEM := string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der}))
	if _, err := ParsePublicKeyPEM(ecPEM); err == nil {
		t.Fatal("ParsePublicKeyPEM accepted an EC key")
	}

	template := &x509.Certificate{
		SerialNumber: big.NewInt(2),
		Subject:      pkix.Name{CommonName: "ibex-policy-ec"},
		NotBefore:    baseTime.Add(-time.Hour),
		NotAfter:     baseTime.Add(time.Hour),
	}
	certDER, err := x509.CreateCertificate(rand.Reader, template, template, &ecKey.PublicKey, ecKey)
	if err != nil {
		t.Fatal(err)
	}
	ecCertPEM := string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: certDER}))
	if _, err := ParsePublicKeyPEM(ecCertPEM); err == nil {
		t.Fatal("ParsePublicKeyPEM accepted an EC certificate")
	}
}

func TestNewIssuerRejectsNonRSAPrivateKeys(t *testing.T) {
	ecKey, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	ecDER, err := x509.MarshalPKCS8PrivateKey(ecKey)
	if err != nil {
		t.Fatal(err)
	}
	ecPEM := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: ecDER}))
	if _, err := NewIssuer(IssuerConfig{PrivateKeyPEM: ecPEM, KeyID: "v1", Epoch: 1}); err == nil {
		t.Fatal("NewIssuer accepted an EC private key")
	}

	garbagePEM := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: []byte("garbage")}))
	if _, err := NewIssuer(IssuerConfig{PrivateKeyPEM: garbagePEM, KeyID: "v1", Epoch: 1}); err == nil {
		t.Fatal("NewIssuer accepted a malformed private key")
	}
}
