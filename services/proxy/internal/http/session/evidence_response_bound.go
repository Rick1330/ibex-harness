package session

import (
	"context"
	"errors"
	"reflect"

	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

var (
	errResponseBoundPersisterUnavailable = errors.New("evidence persister is unavailable")
	errResponseBoundFenceUnavailable     = errors.New("session evidence: authoritative session fence unavailable")
	errResponseBoundFenceInvalid         = errors.New("session evidence: invalid authoritative session fence")
)

// PersistResponseBoundInput carries the inputs for a synchronous response-bound
// evidence write.
type PersistResponseBoundInput struct {
	Persister  EvidencePersister
	FenceStore any
	Snap       httptrace.AssembleInput
	Meta       SnapshotMeta
	Extras     EvidenceExtras
	Profile    EvidenceAckProfile
}

// PreflightInput carries the inputs for a response-bound evidence preflight.
type PreflightInput struct {
	Persister  EvidencePersister
	FenceStore any
	OrgID      uuid.UUID
	SessionID  uuid.UUID
}

// PersistResponseBoundEvidence builds certified evidence from the authoritative
// session fence and persists it synchronously. Response-bound callers pass
// EvidenceAckProfile{Required: true, AllowUncertified: false} and must write
// the returned outcome before committing any provider response.
//
// fenceStore may be any value that implements LookupEvidenceFence (for example
// the session store); missing, non-conforming, or typed-nil stores fail closed.
func PersistResponseBoundEvidence(ctx context.Context, input PersistResponseBoundInput) EvidencePersistOutcome {
	p := EffectiveEvidence(input.Persister)
	if p == nil {
		return responseBoundUnavailable(input.Snap, input.Meta, input.Extras, errResponseBoundPersisterUnavailable)
	}
	store, err := effectiveFenceLookup(input.FenceStore)
	if err != nil {
		return responseBoundUnavailable(input.Snap, input.Meta, input.Extras, err)
	}
	run, err := BuildCertifiedEvidenceRun(ctx, store, input.Snap, input.Meta, input.Extras)
	if err != nil {
		return responseBoundUnavailable(input.Snap, input.Meta, input.Extras, err)
	}
	return PersistEvidenceForProfile(ctx, p, run, input.Profile)
}

func responseBoundUnavailable(snap httptrace.AssembleInput, meta SnapshotMeta, extras EvidenceExtras, err error) EvidencePersistOutcome {
	return EvidencePersistOutcome{
		Input:  BuildEvidenceRun(snap, meta, extras),
		Status: EvidenceAckUnavailable,
		Err:    err,
	}
}

// PreflightResponseBoundEvidence verifies the response-bound prerequisites
// before the provider is called: a usable persister, a fence-capable store,
// tenant/session identity, and a valid authoritative session fence.
func PreflightResponseBoundEvidence(ctx context.Context, input PreflightInput) error {
	if EffectiveEvidence(input.Persister) == nil {
		return errResponseBoundPersisterUnavailable
	}
	store, err := effectiveFenceLookup(input.FenceStore)
	if err != nil {
		return err
	}
	return verifySessionFence(ctx, store, input.OrgID, input.SessionID)
}

func verifySessionFence(ctx context.Context, store evidenceFenceLookup, orgID, sessionID uuid.UUID) error {
	if orgID == uuid.Nil {
		return errResponseBoundFenceUnavailable
	}
	if sessionID == uuid.Nil {
		return errResponseBoundFenceUnavailable
	}
	fence, err := store.LookupEvidenceFence(ctx, orgID, sessionID)
	if err != nil {
		return errResponseBoundFenceUnavailable
	}
	if !validSessionFence(fence, sessionID) {
		return errResponseBoundFenceInvalid
	}
	return nil
}

func validSessionFence(fence pkgsession.EvidenceFence, sessionID uuid.UUID) bool {
	if fence.ResourceType != "session" {
		return false
	}
	if fence.ResourceID != sessionID {
		return false
	}
	return fence.ResourceVersion > 0
}

func effectiveFenceLookup(store any) (evidenceFenceLookup, error) {
	if store == nil {
		return nil, errResponseBoundFenceUnavailable
	}
	v := reflect.ValueOf(store)
	switch v.Kind() {
	case reflect.Chan, reflect.Func, reflect.Interface, reflect.Map, reflect.Pointer, reflect.Slice:
		if v.IsNil() {
			return nil, errResponseBoundFenceUnavailable
		}
	}
	lookup, ok := store.(evidenceFenceLookup)
	if !ok {
		return nil, errResponseBoundFenceUnavailable
	}
	if lookup == nil {
		return nil, errResponseBoundFenceUnavailable
	}
	return lookup, nil
}
