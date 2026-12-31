package crypto

import (
	"bytes"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"strings"
	"testing"
)

func deterministicAgentMemoryTestKey() string {
	key := make([]byte, 32)
	for i := range key {
		key[i] = byte(i)
	}
	return base64.StdEncoding.EncodeToString(key)
}

var agentMemoryTestKeyBase64 = deterministicAgentMemoryTestKey()

const (
	agentMemoryTestKeyID    = "v1"
	agentMemoryTestTokenID  = "44444444-4444-4444-8444-444444444444"
	agentMemoryTestOrgID    = "11111111-1111-4111-8111-111111111111"
	agentMemoryTestAgentID  = "22222222-2222-4222-8222-222222222222"
	agentMemoryTestPrefix   = "ibex_pat_33333333-3333-4333-8333-333333333333"
	agentMemoryTestToken    = "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	agentMemoryTestAADHex   = "0000001f696265782e6167656e742d6d656d6f72792d63726564656e7469616c2e76310000000276310000002434343434343434342d343434342d343434342d383434342d3434343434343434343434340000002431313131313131312d313131312d343131312d383131312d3131313131313131313131310000002432323232323232322d323232322d343232322d383232322d3232323232323232323232320000002d696265785f7061745f33333333333333332d333333332d343333332d383333332d333333333333333333333333"
	agentMemoryGoWrappedHex = "ea48cc9426746a98eda98fee36e1d9f4044c0caa20dd1dc61ad3b2f13eb46febc67b5c877c86fc0a26e12879be568128ed22738f507ad65ec67c2cfa"
	agentMemoryGoCipherHex  = "4ba01bfa6c3e967b54ebe4f7518ee046691cdd8015c3ba8fca2960621cc15fc65627346c4387b4ffb94237823d5a7f9ff0773150f6ff1aee4367eb7e78606a37a7667705e0d5a2acfed2530aa867faf8358e99f53bdaca0786f3"
	agentMemoryPyWrappedHex = "a03864f90e64e95b4227fee0a8577b1d2e930f206476ce146ec58adf924ef531420d1a8e3b33d26874c5cd36779c350e921093876d3f6f3e22e5ac3a"
	agentMemoryPyCipherHex  = "187fa727e0e4ac449a7a8e65de41cfdfe7fa50ad08730884a37aa4adad4e64cb8c41fcb3dfaf34eb1718bb8071e66bdf938af27bc21b3ec95f16a663740920b91ae947970c22b8f33128ff54ae5902704b3329ff3479269f3960"
)

func agentMemoryTestKey(t *testing.T) MasterKey {
	t.Helper()
	mk, err := ParseMasterKeyBase64(agentMemoryTestKeyBase64)
	if err != nil {
		t.Fatalf("parse test key: %v", err)
	}
	return mk
}

func agentMemoryTestBinding() AgentMemoryCredentialBinding {
	return AgentMemoryCredentialBinding{
		KeyID:       agentMemoryTestKeyID,
		TokenID:     agentMemoryTestTokenID,
		OrgID:       agentMemoryTestOrgID,
		AgentID:     agentMemoryTestAgentID,
		TokenPrefix: agentMemoryTestPrefix,
	}
}

func agentMemoryBindingWith(mutate func(*AgentMemoryCredentialBinding)) AgentMemoryCredentialBinding {
	binding := agentMemoryTestBinding()
	mutate(&binding)
	return binding
}

func agentMemoryTestAAD() []byte {
	return AgentMemoryCredentialAAD(agentMemoryTestBinding())
}

func decodeHex(t *testing.T, value string) []byte {
	t.Helper()
	out, err := hex.DecodeString(value)
	if err != nil {
		t.Fatalf("decode hex: %v", err)
	}
	return out
}

func sealTestBlob(t *testing.T, mk MasterKey, _ []byte) SealedBlob {
	t.Helper()
	blob, err := SealAgentMemoryCredential(AgentMemoryCredentialSealRequest{
		Master:  mk,
		Binding: agentMemoryTestBinding(),
		Token:   agentMemoryTestToken,
	})
	if err != nil {
		t.Fatalf("SealAgentMemoryCredential: %v", err)
	}
	return blob
}

func openTestBlob(mk MasterKey, blob SealedBlob, _ []byte) (string, error) {
	plain, err := OpenAgentMemoryCredential(mk, agentMemoryTestBinding(), blob)
	return string(plain), err
}

func TestAgentMemoryCredentialAADMatchesCanonicalEncoding(t *testing.T) {
	got := hex.EncodeToString(agentMemoryTestAAD())
	if got != agentMemoryTestAADHex {
		t.Fatalf("AAD = %s, want %s", got, agentMemoryTestAADHex)
	}
	// UUID fields are canonical lowercase on both sides.
	upper := AgentMemoryCredentialAAD(AgentMemoryCredentialBinding{
		KeyID:       agentMemoryTestKeyID,
		TokenID:     "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA",
		OrgID:       "BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB",
		AgentID:     "CCCCCCCC-CCCC-4CCC-8CCC-CCCCCCCCCCCC",
		TokenPrefix: agentMemoryTestPrefix,
	})
	lower := AgentMemoryCredentialAAD(AgentMemoryCredentialBinding{
		KeyID:       agentMemoryTestKeyID,
		TokenID:     "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
		OrgID:       "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
		AgentID:     "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
		TokenPrefix: agentMemoryTestPrefix,
	})
	if !bytes.Equal(upper, lower) {
		t.Fatalf("uppercase UUID AAD = %x, want canonical lowercase encoding %x", upper, lower)
	}
}

func TestSealOpenWithAADRoundTripAndFormat(t *testing.T) {
	mk := agentMemoryTestKey(t)
	aad := agentMemoryTestAAD()
	blob := sealTestBlob(t, mk, aad)
	assertAgentMemoryBlobFormat(t, blob)
	got, err := openTestBlob(mk, blob, aad)
	if err != nil {
		t.Fatalf("OpenWithAAD: %v", err)
	}
	if got != agentMemoryTestToken {
		t.Fatal("plaintext mismatch")
	}
	assertLegacySealOpenCompatible(t, mk)
}

func assertAgentMemoryBlobFormat(t *testing.T, blob SealedBlob) {
	t.Helper()
	if blob.KeyID != agentMemoryTestKeyID {
		t.Fatalf("KeyID = %q", blob.KeyID)
	}
	if len(blob.WrappedDEK) != wrappedDEKSize {
		t.Fatalf("wrapped DEK length = %d, want %d", len(blob.WrappedDEK), wrappedDEKSize)
	}
	wantCtLen := NonceSizeGCM + len(agentMemoryTestToken) + gcmTagSize
	if len(blob.Ciphertext) != wantCtLen {
		t.Fatalf("ciphertext length = %d, want %d", len(blob.Ciphertext), wantCtLen)
	}
	if bytes.Contains(blob.Ciphertext, []byte(agentMemoryTestToken)) {
		t.Fatal("ciphertext contains plaintext token")
	}
}

func assertLegacySealOpenCompatible(t *testing.T, mk MasterKey) {
	t.Helper()
	// Seal with nil AAD is compatible with the existing Open.
	legacy, err := Seal(mk, "v1", []byte("secret"))
	if err != nil {
		t.Fatalf("Seal: %v", err)
	}
	if plain, err := Open(mk, legacy); err != nil || string(plain) != "secret" {
		t.Fatalf("Open legacy = %q, %v", plain, err)
	}
}

func TestOpenWithAADRejectsAADFieldTamperAndWrongKey(t *testing.T) {
	mk := agentMemoryTestKey(t)
	aad := agentMemoryTestAAD()
	blob := sealTestBlob(t, mk, aad)
	tamperedBindings := map[string]AgentMemoryCredentialBinding{
		"key_id": agentMemoryBindingWith(func(b *AgentMemoryCredentialBinding) {
			b.KeyID = "v2"
		}),
		"token_id": agentMemoryBindingWith(func(b *AgentMemoryCredentialBinding) {
			b.TokenID = "55555555-5555-4555-8555-555555555555"
		}),
		"org_id": agentMemoryBindingWith(func(b *AgentMemoryCredentialBinding) {
			b.OrgID = "99999999-9999-4999-8999-999999999999"
		}),
		"agent_id": agentMemoryBindingWith(func(b *AgentMemoryCredentialBinding) {
			b.AgentID = "88888888-8888-4888-8888-888888888888"
		}),
		"token_prefix": agentMemoryBindingWith(func(b *AgentMemoryCredentialBinding) {
			b.TokenPrefix = "ibex_pat_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
		}),
	}
	for name, other := range tamperedBindings {
		t.Run("aad_"+name, func(t *testing.T) {
			if _, err := OpenAgentMemoryCredential(mk, other, blob); !errors.Is(err, ErrOpenFailed) {
				t.Fatalf("OpenAgentMemoryCredential with changed %s error = %v, want ErrOpenFailed", name, err)
			}
		})
	}
	otherKey := testMaster(t)
	if _, err := openTestBlob(otherKey, blob, aad); !errors.Is(err, ErrOpenFailed) {
		t.Fatalf("OpenWithAAD with wrong key error = %v, want ErrOpenFailed", err)
	}
}

func TestOpenWithAADRejectsMalformedAndTamperedBlobs(t *testing.T) {
	mk := agentMemoryTestKey(t)
	aad := agentMemoryTestAAD()
	blob := sealTestBlob(t, mk, aad)
	assertOpenRejectsTamperedBlob(t, mk, blob, aad)
	for _, tc := range malformedBlobCases(blob) {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := openTestBlob(mk, tc.blob, aad); !errors.Is(err, ErrInvalidSealedBlob) {
				t.Fatalf("OpenWithAAD error = %v, want ErrInvalidSealedBlob", err)
			}
		})
	}
	assertSealRejectsInvalidPlaintext(t, mk, aad)
}

func assertOpenRejectsTamperedBlob(t *testing.T, mk MasterKey, blob SealedBlob, aad []byte) {
	t.Helper()
	tamperedCipher := cloneSealed(blob)
	tamperedCipher.Ciphertext[len(tamperedCipher.Ciphertext)-1] ^= 0xff
	if _, err := openTestBlob(mk, tamperedCipher, aad); !errors.Is(err, ErrOpenFailed) {
		t.Fatalf("tampered ciphertext error = %v, want ErrOpenFailed", err)
	}
	tamperedWrapped := cloneSealed(blob)
	tamperedWrapped.WrappedDEK[len(tamperedWrapped.WrappedDEK)-1] ^= 0xff
	if _, err := openTestBlob(mk, tamperedWrapped, aad); !errors.Is(err, ErrOpenFailed) {
		t.Fatalf("tampered wrapped DEK error = %v, want ErrOpenFailed", err)
	}
}

func malformedBlobCases(blob SealedBlob) []struct {
	name string
	blob SealedBlob
} {
	return []struct {
		name string
		blob SealedBlob
	}{
		{"wrapped_short", SealedBlob{Ciphertext: blob.Ciphertext, WrappedDEK: blob.WrappedDEK[:wrappedDEKSize-1], KeyID: "v1"}},
		{"wrapped_long", SealedBlob{Ciphertext: blob.Ciphertext, WrappedDEK: append(append([]byte(nil), blob.WrappedDEK...), 0), KeyID: "v1"}},
		{"wrapped_nil", SealedBlob{Ciphertext: blob.Ciphertext, WrappedDEK: nil, KeyID: "v1"}},
		{"ciphertext_short", SealedBlob{Ciphertext: blob.Ciphertext[:minCiphertextSize-1], WrappedDEK: blob.WrappedDEK, KeyID: "v1"}},
		{"ciphertext_nil", SealedBlob{Ciphertext: nil, WrappedDEK: blob.WrappedDEK, KeyID: "v1"}},
		{"ciphertext_long", SealedBlob{Ciphertext: make([]byte, maxCiphertextSize+1), WrappedDEK: blob.WrappedDEK, KeyID: "v1"}},
	}
}

func assertSealRejectsInvalidPlaintext(t *testing.T, mk MasterKey, _ []byte) {
	t.Helper()
	binding := agentMemoryTestBinding()
	if _, err := SealAgentMemoryCredential(AgentMemoryCredentialSealRequest{
		Master: mk, Binding: binding,
	}); err == nil {
		t.Fatal("SealAgentMemoryCredential accepted empty token")
	}
	oversized := strings.Repeat("a", maxAgentMemoryCredentialTokenBytes+1)
	if _, err := SealAgentMemoryCredential(AgentMemoryCredentialSealRequest{
		Master: mk, Binding: binding, Token: oversized,
	}); err == nil {
		t.Fatal("SealAgentMemoryCredential accepted oversized token")
	}
}

// TestOpenWithAADOpensSealedVectors guards the cross-language vectors embedded
// in the Python test suite: both the Python-sealed and Go-sealed constants must
// open with the canonical AAD.
func TestOpenWithAADOpensSealedVectors(t *testing.T) {
	mk := agentMemoryTestKey(t)
	vectors := []struct {
		name       string
		wrappedHex string
		cipherHex  string
	}{
		{"python", agentMemoryPyWrappedHex, agentMemoryPyCipherHex},
		{"go", agentMemoryGoWrappedHex, agentMemoryGoCipherHex},
	}
	for _, tc := range vectors {
		t.Run(tc.name, func(t *testing.T) {
			blob := SealedBlob{
				WrappedDEK: decodeHex(t, tc.wrappedHex),
				Ciphertext: decodeHex(t, tc.cipherHex),
				KeyID:      agentMemoryTestKeyID,
			}
			got, err := openTestBlob(mk, blob, agentMemoryTestAAD())
			if err != nil {
				t.Fatalf("OpenWithAAD(%s vector): %v", tc.name, err)
			}
			if got != agentMemoryTestToken {
				t.Fatalf("%s vector plaintext = %q", tc.name, got)
			}
		})
	}
}

func TestSealAgentMemoryCredentialRequiresKeyID(t *testing.T) {
	master, binding := agentMemoryTestKey(t), agentMemoryTestBinding()
	binding.KeyID = ""
	if _, err := SealAgentMemoryCredential(AgentMemoryCredentialSealRequest{
		Master: master, Binding: binding, Token: agentMemoryTestToken,
	}); err == nil {
		t.Fatal("empty key id sealed without error")
	}
}

func TestOpenAgentMemoryCredentialRejectsOversizedPlaintext(t *testing.T) {
	master, binding := agentMemoryTestKey(t), agentMemoryTestBinding()
	long := make([]byte, maxAgentMemoryCredentialTokenBytes+1)
	for i := range long {
		long[i] = 'a'
	}
	blob, err := SealWithAAD(SealRequest{
		Master: master, KeyID: binding.KeyID, Plaintext: long,
		AAD: AgentMemoryCredentialAAD(binding),
	})
	if err != nil {
		t.Fatalf("generic seal: %v", err)
	}
	if _, err := OpenAgentMemoryCredential(master, binding, blob); err == nil {
		t.Fatal("oversized plaintext opened without error")
	}
}
