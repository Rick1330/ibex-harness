package bootstrap

import (
	"context"
	"database/sql"
	"fmt"
	"strings"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/google/uuid"
)

// memoryCredentialSet is the parsed map plus the precomputed prefixes and hashes.
// It lives behind a pointer in bootstrapConfig so the config stays comparable.
type memoryCredentialSet struct {
	entries  []memoryCredentialEntry
	prepared []preparedAgentMemoryCredential
}

// preparedMemoryCredentials returns the precomputed entries for the run path,
// or nil when the map is unset.
func (c bootstrapConfig) preparedMemoryCredentials() []preparedAgentMemoryCredential {
	if c.agentMemoryCredentials == nil {
		return nil
	}
	return c.agentMemoryCredentials.prepared
}

// preparedAgentMemoryCredential is one validated map entry with its Argon2id
// hash and token prefix precomputed before the bootstrap transaction begins.
// Only the hash reaches the database; the token value stays in memory.
type preparedAgentMemoryCredential struct {
	index   int
	orgID   uuid.UUID
	agentID uuid.UUID
	hash    string
	prefix  string
}

// prepareAgentMemoryCredentials validates (when the config was built directly
// rather than through loadBootstrapConfig) and hashes every entry. Hashing
// happens before BeginTx and before the DB timeout starts, so the transaction
// holds no advisory lock while Argon2id runs and still receives its full
// timeout.
func prepareAgentMemoryCredentials(cfg bootstrapConfig) (*memoryCredentialSet, error) {
	entries, err := resolveMemoryCredentialEntries(cfg)
	if err != nil {
		return nil, err
	}
	if len(entries) == 0 {
		return nil, nil
	}
	prepared, err := prepareCredentialEntries(entries, cfg.MemoryToken)
	if err != nil {
		return nil, err
	}
	return &memoryCredentialSet{entries: entries, prepared: prepared}, nil
}

func resolveMemoryCredentialEntries(cfg bootstrapConfig) ([]memoryCredentialEntry, error) {
	if cfg.agentMemoryCredentials != nil {
		return cfg.agentMemoryCredentials.entries, nil
	}
	if strings.TrimSpace(cfg.MemoryCredentials) == "" {
		return nil, nil
	}
	return parseMemoryCredentials(cfg.MemoryCredentials, memoryCredentialsEnvVar)
}

func prepareCredentialEntries(
	entries []memoryCredentialEntry,
	legacyToken string,
) ([]preparedAgentMemoryCredential, error) {
	prepared := make([]preparedAgentMemoryCredential, 0, len(entries))
	return appendPreparedCredentials(prepared, entries, legacyToken, 0)
}

func appendPreparedCredentials(
	prepared []preparedAgentMemoryCredential,
	entries []memoryCredentialEntry,
	legacyToken string,
	index int,
) ([]preparedAgentMemoryCredential, error) {
	if index >= len(entries) {
		return prepared, nil
	}
	item, err := prepareCredentialEntry(index, entries[index], legacyToken)
	if err != nil {
		return nil, err
	}
	return appendPreparedCredentials(append(prepared, item), entries, legacyToken, index+1)
}

func prepareCredentialEntry(
	index int,
	entry memoryCredentialEntry,
	legacyToken string,
) (preparedAgentMemoryCredential, error) {
	if collidesWithLegacyMemoryToken(entry.token, legacyToken) {
		return preparedAgentMemoryCredential{}, fmt.Errorf(
			"%s entry %d token must differ from IBEX_MEMORY_API_TOKEN",
			memoryCredentialsEnvVar, index,
		)
	}
	hash, err := crypto.HashToken(entry.token, crypto.ProductionParams())
	if err != nil {
		return preparedAgentMemoryCredential{}, fmt.Errorf(
			"hash %s entry %d: %w", memoryCredentialsEnvVar, index, err,
		)
	}
	return preparedAgentMemoryCredential{
		index: index, orgID: entry.orgID, agentID: entry.agentID,
		hash: hash, prefix: entry.prefix,
	}, nil
}

func collidesWithLegacyMemoryToken(entryToken, legacyToken string) bool {
	if legacyToken == "" {
		return false
	}
	return entryToken == legacyToken
}

// reconcileOptionalAgentMemoryCredentials writes one managed per-agent memory
// token per entry, only when the operator supplied the map. It returns how many
// rows were inserted or updated.
func reconcileOptionalAgentMemoryCredentials(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (int, error) {
	prepared := cfg.preparedMemoryCredentials()
	if len(prepared) == 0 {
		return 0, nil
	}
	if err := validateAgentMemoryOrgEntries(prepared, orgID); err != nil {
		return 0, err
	}
	if err := reconcileAgentMemoryEntries(ctx, tx, prepared, orgID); err != nil {
		return 0, err
	}
	return len(prepared), nil
}

func validateAgentMemoryOrgEntries(
	entries []preparedAgentMemoryCredential,
	orgID uuid.UUID,
) error {
	return validateAgentMemoryOrgEntryAt(entries, orgID, 0)
}

func validateAgentMemoryOrgEntryAt(
	entries []preparedAgentMemoryCredential,
	orgID uuid.UUID,
	index int,
) error {
	if index >= len(entries) {
		return nil
	}
	if err := validateAgentMemoryOrgEntry(entries[index], orgID); err != nil {
		return err
	}
	return validateAgentMemoryOrgEntryAt(entries, orgID, index+1)
}

func validateAgentMemoryOrgEntry(entry preparedAgentMemoryCredential, orgID uuid.UUID) error {
	if entry.orgID == orgID {
		return nil
	}
	return fmt.Errorf(
		"%s entry %d names organization %s, which is not the bootstrapped organization %s",
		memoryCredentialsEnvVar, entry.index, entry.orgID, orgID,
	)
}

type agentMemoryReconciler struct {
	ctx   context.Context
	tx    *sql.Tx
	orgID uuid.UUID
}

func reconcileAgentMemoryEntries(
	ctx context.Context,
	tx *sql.Tx,
	entries []preparedAgentMemoryCredential,
	orgID uuid.UUID,
) error {
	reconciler := agentMemoryReconciler{ctx: ctx, tx: tx, orgID: orgID}
	return reconciler.reconcileAt(entries, 0)
}

func (r agentMemoryReconciler) reconcileAt(
	entries []preparedAgentMemoryCredential,
	index int,
) error {
	if index >= len(entries) {
		return nil
	}
	entry := entries[index]
	if err := reconcileAgentMemoryCredential(r.ctx, r.tx, entry, r.orgID); err != nil {
		return err
	}
	return r.reconcileAt(entries, index+1)
}

// reconcileAgentMemoryCredential calls the per-agent definer for one entry and
// maps its outcome to an operator-facing error naming the entry, never token.
func reconcileAgentMemoryCredential(
	ctx context.Context,
	tx *sql.Tx,
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
) error {
	var outcome string
	var tokenID uuid.NullUUID
	if err := tx.QueryRowContext(ctx, upsertAgentServiceTokenSQL,
		entry.orgID.String(), entry.agentID.String(), entry.hash, entry.prefix,
		int64(permissions.MemoryRead|permissions.MemoryWrite),
	).Scan(&outcome, &tokenID); err != nil {
		return fmt.Errorf("write per-agent memory service token: %w", err)
	}
	return agentServiceTokenOutcome(outcome, entry, orgID)
}

// agentServiceTokenOutcome maps bootstrap_upsert_agent_service_token to the
// error the operator sees, or nil for the two outcomes that wrote the row.
func agentServiceTokenOutcome(
	outcome string,
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
) error {
	switch outcome {
	case outcomeInserted, outcomeUpdated:
		return nil
	case outcomeOrgMissing:
		return fmt.Errorf(
			"organization %s is missing or soft-deleted; cannot bind per-agent memory credentials",
			orgID,
		)
	case outcomeAgentInvalid:
		return fmt.Errorf(
			"%s entry %d names agent %s, which is not an active agent in organization %s",
			memoryCredentialsEnvVar, entry.index, entry.agentID, orgID,
		)
	case outcomePrefixConflict:
		return fmt.Errorf(
			"%s entry %d token is already bound to another token; use a fresh value",
			memoryCredentialsEnvVar, entry.index,
		)
	case outcomeRevokedRefused:
		return fmt.Errorf(
			"memory-agent-service token for agent %s is revoked; refusing to reactivate it; "+
				"delete the revoked managed row(s) and then issue a new token (see RUNBOOK-credential-rotation.md)",
			entry.agentID,
		)
	default:
		return fmt.Errorf("write per-agent memory service token: unrecognised outcome %q", outcome)
	}
}
