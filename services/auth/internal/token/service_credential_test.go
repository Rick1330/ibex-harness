package token

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"errors"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
)

const testServiceCredential = "service-credential-0123456789abcdef0123456789"

type stubServiceCredentialLookup struct {
	row       repository.ServiceCredentialRow
	err       error
	gotDigest []byte
	calls     int
}

func (s *stubServiceCredentialLookup) FindServiceCredentialByHash(
	_ context.Context, hash []byte,
) (repository.ServiceCredentialRow, error) {
	s.calls++
	s.gotDigest = append([]byte(nil), hash...)
	return s.row, s.err
}

func activeServiceCredentialRow(raw, purpose string) repository.ServiceCredentialRow {
	digest := sha256.Sum256([]byte(raw))
	return repository.ServiceCredentialRow{
		ID:        "cred-1",
		OrgID:     "org-a",
		OrgStatus: "active",
		Purpose:   purpose,
		TokenHash: digest[:],
	}
}

func TestServiceCredentialValidator_AcceptsActivePurposeBoundCredential(t *testing.T) {
	t.Parallel()
	for _, purpose := range []string{
		ServiceCredentialPurposeLifecycle,
		ServiceCredentialPurposeIssue,
	} {
		t.Run(purpose, func(t *testing.T) {
			t.Parallel()
			raw := "service-credential-0123456789abcdef0123456789-" + purpose
			lookup := &stubServiceCredentialLookup{row: activeServiceCredentialRow(raw, purpose)}
			validator, err := NewServiceCredentialValidator(lookup)
			if err != nil {
				t.Fatalf("validator: %v", err)
			}
			credential, err := validator.Validate(context.Background(), raw)
			if err != nil {
				t.Fatalf("validate: %v", err)
			}
			if credential.OrgID != "org-a" || credential.Purpose != purpose {
				t.Fatalf("credential=%+v", credential)
			}
			want := sha256.Sum256([]byte(raw))
			if string(lookup.gotDigest) != string(want[:]) {
				t.Fatal("lookup digest does not match SHA-256 of the credential")
			}
		})
	}
}

func TestServiceCredentialValidator_RejectsShortOrOversizedValueWithoutLookup(t *testing.T) {
	t.Parallel()
	lookup := &stubServiceCredentialLookup{}
	validator, err := NewServiceCredentialValidator(lookup)
	if err != nil {
		t.Fatalf("validator: %v", err)
	}
	values := []string{
		"",
		"short",
		strings.Repeat("a", MinServiceCredentialBytes-1),
		strings.Repeat("a", MaxServiceCredentialBytes+1),
	}
	for _, value := range values {
		_, err := validator.Validate(context.Background(), value)
		if !errors.Is(err, ErrInvalidServiceCredential) {
			t.Fatalf("len=%d: err=%v", len(value), err)
		}
		if strings.Contains(err.Error(), value) && value != "" {
			t.Fatal("refusal echoed the credential value")
		}
	}
	if lookup.calls != 0 {
		t.Fatalf("lookup called %d times for out-of-bounds values", lookup.calls)
	}
}

func TestServiceCredentialValidator_RejectsInactiveOrMismatchedRow(t *testing.T) {
	t.Parallel()
	raw := testServiceCredential
	wrongDigest := sha256.Sum256([]byte("other-credential-0123456789abcdef012345678"))
	cases := []struct {
		name string
		row  repository.ServiceCredentialRow
	}{
		{
			name: "hash mismatch",
			row: repository.ServiceCredentialRow{
				OrgID: "org-a", OrgStatus: "active",
				Purpose: ServiceCredentialPurposeLifecycle, TokenHash: wrongDigest[:],
			},
		},
		{
			name: "empty org",
			row: repository.ServiceCredentialRow{
				OrgStatus: "active", Purpose: ServiceCredentialPurposeLifecycle,
				TokenHash: activeServiceCredentialRow(raw, ServiceCredentialPurposeLifecycle).TokenHash,
			},
		},
		{
			name: "suspended org",
			row: repository.ServiceCredentialRow{
				OrgID: "org-a", OrgStatus: "suspended",
				Purpose:   ServiceCredentialPurposeLifecycle,
				TokenHash: activeServiceCredentialRow(raw, ServiceCredentialPurposeLifecycle).TokenHash,
			},
		},
		{
			name: "unknown purpose",
			row: repository.ServiceCredentialRow{
				OrgID: "org-a", OrgStatus: "active", Purpose: "other",
				TokenHash: activeServiceCredentialRow(raw, ServiceCredentialPurposeLifecycle).TokenHash,
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			validator, err := NewServiceCredentialValidator(&stubServiceCredentialLookup{row: tc.row})
			if err != nil {
				t.Fatalf("validator: %v", err)
			}
			_, err = validator.Validate(context.Background(), raw)
			if !errors.Is(err, ErrInvalidServiceCredential) {
				t.Fatalf("err=%v", err)
			}
			if strings.Contains(err.Error(), raw) {
				t.Fatal("refusal echoed the credential value")
			}
		})
	}
}

func newTestServiceCredentialValidator(
	t *testing.T,
	lookup ServiceCredentialLookup,
) *ServiceCredentialValidator {
	t.Helper()
	validator, err := NewServiceCredentialValidator(lookup)
	if err != nil {
		t.Fatalf("validator: %v", err)
	}
	return validator
}

func TestServiceCredentialValidator_MissIsInvalid(t *testing.T) {
	t.Parallel()
	validator := newTestServiceCredentialValidator(
		t, &stubServiceCredentialLookup{err: sql.ErrNoRows},
	)
	_, err := validator.Validate(context.Background(), testServiceCredential)
	if !errors.Is(err, ErrInvalidServiceCredential) {
		t.Fatalf("err=%v", err)
	}
}

func TestServiceCredentialValidator_StoreFailureIsWrapped(t *testing.T) {
	t.Parallel()
	storeErr := errors.New("database unavailable")
	validator := newTestServiceCredentialValidator(
		t, &stubServiceCredentialLookup{err: storeErr},
	)
	_, err := validator.Validate(context.Background(), testServiceCredential)
	if err == nil || errors.Is(err, ErrInvalidServiceCredential) {
		t.Fatalf("err=%v", err)
	}
	if !errors.Is(err, storeErr) {
		t.Fatalf("store failure not wrapped: %v", err)
	}
	if strings.Contains(err.Error(), testServiceCredential) {
		t.Fatal("store failure echoed the credential value")
	}
}

func TestServiceCredentialValidator_NilLookupRefused(t *testing.T) {
	t.Parallel()
	if _, err := NewServiceCredentialValidator(nil); err == nil {
		t.Fatal("expected nil lookup error")
	}
}
