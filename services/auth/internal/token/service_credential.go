package token

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	"errors"
	"fmt"

	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
)

// Service credential purposes. Each purpose is accepted for a disjoint set of
// AuthService RPCs (ADR-0103): lifecycle credentials authenticate
// ValidateOperatorSession, RevokeOperatorSession and ConsumeStepUp; issue
// credentials authenticate IssueOperatorSession.
const (
	ServiceCredentialPurposeLifecycle = "auth_lifecycle"
	ServiceCredentialPurposeIssue     = "auth_issue"

	// MinServiceCredentialBytes is the entropy floor for a machine credential.
	// SHA-256 is acceptable here only because the value is a high-entropy random
	// secret (the supported profile generates 32 random bytes as hex); a short
	// operator-chosen string is refused at startup rather than stored as a
	// fast-hashable secret.
	MinServiceCredentialBytes = 32
	MaxServiceCredentialBytes = 512
)

const serviceCredentialDigestBytes = 32

// ErrInvalidServiceCredential is the generic refusal for an unknown, malformed,
// revoked, wrong-purpose, or inactive-organization service credential.
var ErrInvalidServiceCredential = errors.New("invalid service credential")

// ServiceCredential is the authenticated authority of a service caller.
type ServiceCredential struct {
	OrgID   string
	Purpose string
}

// ServiceCredentialLookup loads one active credential row by its digest.
type ServiceCredentialLookup interface {
	FindServiceCredentialByHash(ctx context.Context, hash []byte) (repository.ServiceCredentialRow, error)
}

// ServiceCredentialValidator authenticates per-org, purpose-bound service
// credentials against the stored SHA-256 digest.
type ServiceCredentialValidator struct {
	lookup ServiceCredentialLookup
}

// NewServiceCredentialValidator constructs a validator over lookup.
func NewServiceCredentialValidator(lookup ServiceCredentialLookup) (*ServiceCredentialValidator, error) {
	if lookup == nil {
		return nil, errors.New("token: nil service credential lookup")
	}
	return &ServiceCredentialValidator{lookup: lookup}, nil
}

// Validate returns the credential's organization and purpose. Any malformed,
// unknown, revoked, inactive-organization, or unknown-purpose credential is
// ErrInvalidServiceCredential. A store failure is returned wrapped so callers
// can answer UNAVAILABLE rather than misreporting a refused credential.
func (v *ServiceCredentialValidator) Validate(ctx context.Context, raw string) (ServiceCredential, error) {
	if len(raw) < MinServiceCredentialBytes || len(raw) > MaxServiceCredentialBytes {
		return ServiceCredential{}, ErrInvalidServiceCredential
	}
	digest := sha256.Sum256([]byte(raw))
	row, err := v.lookup.FindServiceCredentialByHash(ctx, digest[:])
	if err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return ServiceCredential{}, ErrInvalidServiceCredential
		}
		return ServiceCredential{}, fmt.Errorf("service credential lookup: %w", err)
	}
	if len(row.TokenHash) != serviceCredentialDigestBytes ||
		subtle.ConstantTimeCompare(row.TokenHash, digest[:]) != 1 {
		return ServiceCredential{}, ErrInvalidServiceCredential
	}
	if row.OrgStatus != "active" || row.OrgID == "" {
		return ServiceCredential{}, ErrInvalidServiceCredential
	}
	switch row.Purpose {
	case ServiceCredentialPurposeLifecycle, ServiceCredentialPurposeIssue:
		return ServiceCredential{OrgID: row.OrgID, Purpose: row.Purpose}, nil
	default:
		return ServiceCredential{}, ErrInvalidServiceCredential
	}
}
