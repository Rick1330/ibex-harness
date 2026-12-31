package crypto

import (
	"encoding/binary"
	"fmt"
	"strings"
)

// agentMemoryCredentialAADDomain is the fixed first field of the credential
// envelope AAD. It is length-prefixed like every other field.
const agentMemoryCredentialAADDomain = "ibex.agent-memory-credential.v1"

// Bounds for the sealed credential table (migration 000103) and the token
// shape. Generic Seal/Open intentionally accept arbitrary plaintext lengths;
// only the per-agent memory credential path enforces these limits, matching
// the Python sealed.py validator.
const (
	// wrappedDEKSize is nonce || AES-GCM(KEK, DEK) including the tag: 60 bytes.
	wrappedDEKSize = NonceSizeGCM + DEKSize + gcmTagSize
	// minCiphertextSize is the smallest ciphertext the credential table accepts.
	minCiphertextSize = NonceSizeGCM + gcmTagSize + 1
	// maxCiphertextSize is the largest ciphertext the credential table accepts.
	maxCiphertextSize = 512
	// minPlaintextSize and maxPlaintextSize keep a sealed blob inside the
	// ciphertext bounds the credential table enforces.
	minPlaintextSize = 1
	maxPlaintextSize = maxCiphertextSize - NonceSizeGCM - gcmTagSize
	// maxAgentMemoryCredentialTokenBytes matches the Python sealed.py token
	// length limit.
	maxAgentMemoryCredentialTokenBytes = 128
)

// AgentMemoryCredentialBinding names the credential context bound into the
// envelope AAD. UUID fields are canonicalized to lowercase.
type AgentMemoryCredentialBinding struct {
	KeyID       string
	TokenID     string
	OrgID       string
	AgentID     string
	TokenPrefix string
}

// AgentMemoryCredentialAAD returns the canonical additional authenticated data
// for a sealed per-agent memory credential (ADR-0108). Each field is encoded as
// a 4-byte big-endian length followed by its UTF-8 bytes, in this order:
//
//	"ibex.agent-memory-credential.v1", keyID, tokenID, orgID, agentID, tokenPrefix
//
// UUID fields are canonical lowercase.
func AgentMemoryCredentialAAD(binding AgentMemoryCredentialBinding) []byte {
	fields := [6]string{
		agentMemoryCredentialAADDomain,
		binding.KeyID,
		strings.ToLower(binding.TokenID),
		strings.ToLower(binding.OrgID),
		strings.ToLower(binding.AgentID),
		binding.TokenPrefix,
	}
	return encodeAADFields(fields[:])
}

// AgentMemoryCredentialSealRequest is the input to SealAgentMemoryCredential.
type AgentMemoryCredentialSealRequest struct {
	Master  MasterKey
	Binding AgentMemoryCredentialBinding
	Token   string
}

// SealAgentMemoryCredential seals a per-agent memory credential token under the
// canonical AAD. It enforces the token and sealed-envelope bounds the credential
// table expects (wrapped DEK exactly 60 bytes, ciphertext 29..512 bytes,
// plaintext token 1..128 bytes); the generic Seal/SealWithAAD path stays
// unbounded for provider credentials.
func SealAgentMemoryCredential(req AgentMemoryCredentialSealRequest) (SealedBlob, error) {
	if req.Binding.KeyID == "" {
		return SealedBlob{}, fmt.Errorf("crypto: encryption key id required")
	}
	token := []byte(req.Token)
	if len(token) < minPlaintextSize || len(token) > maxAgentMemoryCredentialTokenBytes {
		return SealedBlob{}, fmt.Errorf(
			"crypto: memory credential token must be between %d and %d bytes",
			minPlaintextSize, maxAgentMemoryCredentialTokenBytes,
		)
	}
	blob, err := SealWithAAD(SealRequest{
		Master:    req.Master,
		KeyID:     req.Binding.KeyID,
		Plaintext: token,
		AAD:       AgentMemoryCredentialAAD(req.Binding),
	})
	if err != nil {
		return SealedBlob{}, err
	}
	if err := ValidateAgentMemoryCredentialBlob(blob); err != nil {
		return SealedBlob{}, err
	}
	return blob, nil
}

// OpenAgentMemoryCredential unwraps and decrypts a per-agent memory credential
// after enforcing the credential table's envelope bounds. It is the strict
// counterpart to SealAgentMemoryCredential; the generic Open/OpenWithAAD path
// remains unbounded.
func OpenAgentMemoryCredential(
	master MasterKey,
	binding AgentMemoryCredentialBinding,
	blob SealedBlob,
) ([]byte, error) {
	if err := ValidateAgentMemoryCredentialBlob(blob); err != nil {
		return nil, err
	}
	plain, err := OpenWithAAD(OpenRequest{
		Master: master,
		Blob:   blob,
		AAD:    AgentMemoryCredentialAAD(binding),
	})
	if err != nil {
		return nil, err
	}
	if len(plain) < minPlaintextSize || len(plain) > maxAgentMemoryCredentialTokenBytes {
		return nil, ErrInvalidSealedBlob
	}
	return plain, nil
}

// ValidateAgentMemoryCredentialBlob checks the sealed envelope lengths the
// credential table enforces: wrapped DEK exactly 60 bytes, ciphertext 29..512.
func ValidateAgentMemoryCredentialBlob(blob SealedBlob) error {
	if len(blob.WrappedDEK) != wrappedDEKSize {
		return ErrInvalidSealedBlob
	}
	if len(blob.Ciphertext) < minCiphertextSize || len(blob.Ciphertext) > maxCiphertextSize {
		return ErrInvalidSealedBlob
	}
	return nil
}

func encodeAADFields(fields []string) []byte {
	total := 0
	for _, field := range fields {
		total += 4 + len(field)
	}
	out := make([]byte, 0, total)
	var length [4]byte
	for _, field := range fields {
		binary.BigEndian.PutUint32(length[:], uint32(len(field)))
		out = append(out, length[:]...)
		out = append(out, field...)
	}
	return out
}
