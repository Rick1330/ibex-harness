package crypto

import (
	"crypto/aes"
	"fmt"
)

// SealRequest is the input to SealWithAAD. A nil AAD binds no context.
type SealRequest struct {
	Master    MasterKey
	KeyID     string
	Plaintext []byte
	AAD       []byte
}

// OpenRequest is the input to OpenWithAAD. A nil AAD requires a blob sealed
// without additional authenticated data.
type OpenRequest struct {
	Master MasterKey
	Blob   SealedBlob
	AAD    []byte
}

type gcmSealInput struct {
	key       []byte
	plaintext []byte
	aad       []byte
}

type gcmOpenInput struct {
	key  []byte
	blob []byte
	aad  []byte
}

// SealWithAAD encrypts plaintext under a fresh random DEK wrapped by the master
// key. The same AAD authenticates both the wrapped DEK and the ciphertext so
// neither layer can be transplanted to another context. Envelope format:
//
//	wrapped_dek = nonce(12) || AES-GCM(KEK, DEK, AAD)
//	ciphertext  = nonce(12) || AES-GCM(DEK, plaintext, AAD)
func SealWithAAD(req SealRequest) (SealedBlob, error) {
	if req.KeyID == "" {
		return SealedBlob{}, fmt.Errorf("crypto: encryption key id required")
	}
	dek := GenerateRandomBytes(DEKSize)
	ct, err := gcmSeal(gcmSealInput{key: dek, plaintext: req.Plaintext, aad: req.AAD})
	if err != nil {
		return SealedBlob{}, err
	}
	wrapped, err := gcmSeal(gcmSealInput{key: req.Master[:], plaintext: dek, aad: req.AAD})
	if err != nil {
		return SealedBlob{}, err
	}
	return SealedBlob{
		Ciphertext: ct,
		WrappedDEK: wrapped,
		KeyID:      req.KeyID,
	}, nil
}

// OpenWithAAD unwraps the DEK with the master key and decrypts the ciphertext,
// requiring the same AAD used when sealing. It rejects malformed lengths, a
// wrong master key, tampered ciphertext, tampered wrapped DEK, and mismatched
// AAD.
func OpenWithAAD(req OpenRequest) ([]byte, error) {
	blob := req.Blob
	if len(blob.WrappedDEK) < NonceSizeGCM+aes.BlockSize ||
		len(blob.Ciphertext) < NonceSizeGCM+aes.BlockSize {
		return nil, ErrInvalidSealedBlob
	}
	dek, err := gcmOpen(gcmOpenInput{key: req.Master[:], blob: blob.WrappedDEK, aad: req.AAD})
	if err != nil {
		return nil, ErrOpenFailed
	}
	if len(dek) != DEKSize {
		return nil, ErrInvalidSealedBlob
	}
	plain, err := gcmOpen(gcmOpenInput{key: dek, blob: blob.Ciphertext, aad: req.AAD})
	if err != nil {
		return nil, ErrOpenFailed
	}
	return plain, nil
}
