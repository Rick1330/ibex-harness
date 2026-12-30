package session

import (
	"context"
	"errors"
	"reflect"

	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

var (
	errResponseBoundPersisterUnavailable = errors.New("evidence persister is unavailable")
	errResponseBoundFenceUnavailable     = errors.New("session evidence: authoritative session fence unavailable")
	errResponseBoundFenceInvalid         = errors.New("session evidence: invalid authoritative session fence")
)

// PersistResponseBoundEvidence builds certified evidence from the authoritative
// session fence and persists it synchronously. Response-bound callers pass
// EvidenceAckProfile{Required: true, AllowUncertified: false} and must write
// the returned outcome before committing any provider response.
//
// fenceStore may be any value that implements LookupEvidenceFence (for example
// the session store); missing, non-conforming, or typed-nil stores fail closed.
func PersistResponseBoundEvidence(
	ctx context.Context,
	persister EvidencePersister,
	fenceStore any,
	snap httptrace.AssembleInput,
	meta SnapshotMeta,
	extras EvidenceExtras,
	profile EvidenceAckProfile,
) EvidencePersistOutcome {
	p := EffectiveEvidence(persister)
	if p == nil {
		return responseBoundUnavailable(snap, meta, extras, errResponseBoundPersisterUnavailable)
	}
	store, err := effectiveFenceLookup(fenceStore)
	if err != nil {
		return responseBoundUnavailable(snap, meta, extras, err)
	}
	in, err := BuildCertifiedEvidenceRun(ctx, store, snap, meta, extras)
	if err != nil {
		return responseBoundUnavailable(snap, meta, extras, err)
	}
	return PersistEvidenceForProfile(ctx, p, in, profile)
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
func PreflightResponseBoundEvidence(
	ctx context.Context,
	persister EvidencePersister,
	fenceStore any,
	orgID, sessionID uuid.UUID,
) error {
	if EffectiveEvidence(persister) == nil {
		return errResponseBoundPersisterUnavailable
	}
	store, err := effectiveFenceLookup(fenceStore)
	if err != nil {
		return err
	}
	return verifySessionFence(ctx, store, orgID, sessionID)
}

func verifySessionFence(ctx context.Context, store evidenceFenceLookup, orgID, sessionID uuid.UUID) error {
	if orgID == uuid.Nil || sessionID == uuid.Nil {
		return errResponseBoundFenceUnavailable
	}
	fence, err := store.LookupEvidenceFence(ctx, orgID, sessionID)
	if err != nil {
		return errResponseBoundFenceUnavailable
	}
	if fence.ResourceType != "session" || fence.ResourceID != sessionID || fence.ResourceVersion <= 0 {
		return errResponseBoundFenceInvalid
	}
	return nil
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
	if !ok || lookup == nil {
		return nil, errResponseBoundFenceUnavailable
	}
	return lookup, nil
}
