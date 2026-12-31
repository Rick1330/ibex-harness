package bootstrap

import (
	"context"
	"database/sql"
	"fmt"
	"regexp"
	"strings"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
)

const (
	memoryCredentialKeyEnvVar      = "IBEX_MEMORY_CREDENTIAL_KEY"
	memoryCredentialKeyIDEnvVar    = "IBEX_MEMORY_CREDENTIAL_KEY_ID"
	defaultMemoryCredentialKeyID   = "v1"
	maxMemoryCredentialKeyIDLength = 64
)

// memoryCredentialKeyIDPattern mirrors the SQL CHECK on
// agent_memory_credentials.key_id.
var memoryCredentialKeyIDPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*$`)

// memoryCredentialKey is the parsed sealing key and its identifier.
// configured distinguishes a supplied key from the default that is carried so
// an error-free config stays comparable: only a configured key enables the
// automatic default-agent memory token.
type memoryCredentialKey struct {
	master     crypto.MasterKey
	keyID      string
	configured bool
}

// resolveMemoryCredentialKey validates the key id and decodes the KEK when the
// map has entries or a key value was supplied. Errors name only the env var.
func resolveMemoryCredentialKey(
	keyRaw, keyID string,
	required bool,
) (memoryCredentialKey, error) {
	if keyID == "" {
		keyID = defaultMemoryCredentialKeyID
	}
	if err := validateMemoryCredentialKeyID(keyID); err != nil {
		return memoryCredentialKey{}, err
	}
	if keyRaw == "" {
		if required {
			return memoryCredentialKey{}, fmt.Errorf(
				"%s is required when %s has entries",
				memoryCredentialKeyEnvVar, memoryCredentialsEnvVar,
			)
		}
		return memoryCredentialKey{keyID: keyID}, nil
	}
	master, err := crypto.ParseMasterKeyBase64(keyRaw)
	if err != nil {
		return memoryCredentialKey{}, fmt.Errorf(
			"%s must be a base64-encoded 32-byte key: %w", memoryCredentialKeyEnvVar, err,
		)
	}
	return memoryCredentialKey{master: master, keyID: keyID, configured: true}, nil
}

func validateMemoryCredentialKeyID(keyID string) error {
	if !memoryCredentialKeyIDValid(keyID) {
		return fmt.Errorf(
			"%s must match %s and be at most %d characters",
			memoryCredentialKeyIDEnvVar, memoryCredentialKeyIDPattern, maxMemoryCredentialKeyIDLength,
		)
	}
	return nil
}

func memoryCredentialKeyIDValid(keyID string) bool {
	if len(keyID) < 1 || len(keyID) > maxMemoryCredentialKeyIDLength {
		return false
	}
	return memoryCredentialKeyIDPattern.MatchString(keyID)
}

// memoryCredentialSet is the parsed map plus the precomputed prefixes and hashes.
// It lives behind a pointer in bootstrapConfig so the config stays comparable.
type memoryCredentialSet struct {
	entries  []memoryCredentialEntry
	prepared []preparedAgentMemoryCredential
	key      memoryCredentialKey
}

// preparedMemoryCredentials returns the precomputed entries for the run path,
// or nil when the map is unset.
func (c bootstrapConfig) preparedMemoryCredentials() []preparedAgentMemoryCredential {
	if c.agentMemoryCredentials == nil {
		return nil
	}
	return c.agentMemoryCredentials.prepared
}

// preparedMemoryCredentialKey returns the parsed KEK for the run path.
func (c bootstrapConfig) preparedMemoryCredentialKey() memoryCredentialKey {
	if c.agentMemoryCredentials == nil {
		return memoryCredentialKey{}
	}
	return c.agentMemoryCredentials.key
}

// preparedAgentMemoryCredential is one validated map entry with its Argon2id
// hash and token prefix precomputed before the bootstrap transaction begins.
// Only the hash reaches the database; the token value stays in memory and is
// needed again only to seal the credential after the token id exists.
type preparedAgentMemoryCredential struct {
	index   int
	orgID   uuid.UUID
	agentID uuid.UUID
	token   string
	hash    string
	prefix  string
	// autoMinted marks the token generated in-process for the bootstrapped
	// default agent when the operator map has no entry for it.
	autoMinted bool
}

// prepareAgentMemoryCredentials validates (when the config was built directly
// rather than through loadBootstrapConfig) and hashes every entry. Hashing
// happens before BeginTx and before the DB timeout starts, so the transaction
// holds no advisory lock while Argon2id runs and still receives its full
// timeout. A configured key is retained even when the map is empty, because it
// enables the automatic default-agent token minted inside the transaction.
func prepareAgentMemoryCredentials(cfg bootstrapConfig) (*memoryCredentialSet, error) {
	entries, err := resolveMemoryCredentialEntries(cfg)
	if err != nil {
		return nil, err
	}
	key, err := resolveMemoryCredentialKey(
		cfg.MemoryCredentialKey, cfg.MemoryCredentialKeyID, len(entries) > 0,
	)
	if err != nil {
		return nil, err
	}
	if len(entries) == 0 {
		if !key.configured {
			return nil, nil
		}
		return &memoryCredentialSet{key: key}, nil
	}
	prepared, err := prepareCredentialEntries(entries, cfg.MemoryToken)
	if err != nil {
		return nil, err
	}
	return &memoryCredentialSet{entries: entries, prepared: prepared, key: key}, nil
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
		token: entry.token, hash: hash, prefix: entry.prefix,
	}, nil
}

func collidesWithLegacyMemoryToken(entryToken, legacyToken string) bool {
	if legacyToken == "" {
		return false
	}
	return entryToken == legacyToken
}

// agentMemoryCounts is the per-run per-entry outcome summary: rows written
// (inserted/updated) and inactive agents skipped non-fatally.
type agentMemoryCounts struct {
	managed int
	skipped int
}

// agentMemorySweepCounts is the org-scoped sweep result.
type agentMemorySweepCounts struct {
	revoked int
	deleted int
}

// reconcileOptionalAgentMemoryCredentials writes one managed per-agent memory
// token and one sealed credential per entry, only when the operator supplied
// the map. Inactive agents are skipped non-fatally: archived or soft-deleted
// agents lose their managed token and sealed credential, while paused and
// suspended agents keep them so reactivation resolves the same credential.
func reconcileOptionalAgentMemoryCredentials(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (agentMemoryCounts, error) {
	prepared := cfg.preparedMemoryCredentials()
	if len(prepared) == 0 {
		return agentMemoryCounts{}, nil
	}
	if err := validateAgentMemoryOrgEntries(prepared, orgID); err != nil {
		return agentMemoryCounts{}, err
	}
	key := cfg.preparedMemoryCredentialKey()
	return reconcileAgentMemoryEntries(
		agentMemoryReconciler{ctx: ctx, tx: tx, orgID: orgID, key: key}, prepared,
	)
}

// reconcileAutoMintedDefaultAgentForOrg resolves the bootstrapped default
// agent and reconciles an in-process minted per-agent memory token for it when
// the operator map has no entry for that agent. It is a no-op when no sealing
// key is configured or the organization has no active default agent.
func reconcileAutoMintedDefaultAgentForOrg(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (agentMemoryCounts, error) {
	if !cfg.preparedMemoryCredentialKey().configured {
		return agentMemoryCounts{}, nil
	}
	subjects, err := lookupSubjects(ctx, tx, orgID)
	if err != nil {
		return agentMemoryCounts{}, fmt.Errorf(
			"look up default agent for memory credential: %w", err,
		)
	}
	if !subjects.agent.Valid {
		return agentMemoryCounts{}, nil
	}
	return reconcileAutoMintedDefaultAgent(
		agentMemoryReconciler{
			ctx: ctx, tx: tx, orgID: orgID, key: cfg.preparedMemoryCredentialKey(),
		},
		cfg,
		subjects.agent.UUID,
	)
}

// reconcileAutoMintedDefaultAgent mints and reconciles one per-agent memory
// token for agentID unless the operator map already names that agent or no
// sealing key is configured. The plaintext exists only in memory, is sealed for
// the credential row, and is never copied into a result or an error.
func reconcileAutoMintedDefaultAgent(
	r agentMemoryReconciler,
	cfg bootstrapConfig,
	agentID uuid.UUID,
) (agentMemoryCounts, error) {
	if !r.key.configured {
		return agentMemoryCounts{}, nil
	}
	if hasPreparedMemoryCredentialForAgent(cfg.preparedMemoryCredentials(), r.orgID, agentID) {
		return agentMemoryCounts{}, nil
	}
	entry, err := mintDefaultAgentMemoryCredential(r.orgID, agentID)
	if err != nil {
		return agentMemoryCounts{}, err
	}
	skipped, err := reconcileAgentMemoryCredential(r, entry)
	if err != nil {
		return agentMemoryCounts{}, err
	}
	if skipped {
		return agentMemoryCounts{skipped: 1}, nil
	}
	return agentMemoryCounts{managed: 1}, nil
}

func hasPreparedMemoryCredentialForAgent(
	entries []preparedAgentMemoryCredential,
	orgID, agentID uuid.UUID,
) bool {
	for _, entry := range entries {
		if entry.orgID == orgID && entry.agentID == agentID {
			return true
		}
	}
	return false
}

// mintDefaultAgentMemoryCredential generates a fresh PAT-shaped token for the
// default agent. The row id GeneratePAT returns is unused: the definer allocates
// the token row id and the prefix/wire value already carry a fresh UUID, so
// rotation on each bootstrap run changes both hash and prefix.
func mintDefaultAgentMemoryCredential(
	orgID, agentID uuid.UUID,
) (preparedAgentMemoryCredential, error) {
	plaintext, prefix, _, err := token.GeneratePAT()
	if err != nil {
		return preparedAgentMemoryCredential{}, fmt.Errorf(
			"generate default agent memory token: %w", err,
		)
	}
	hash, err := crypto.HashToken(plaintext, crypto.ProductionParams())
	if err != nil {
		return preparedAgentMemoryCredential{}, fmt.Errorf(
			"hash default agent memory token: %w", err,
		)
	}
	return preparedAgentMemoryCredential{
		index: -1, orgID: orgID, agentID: agentID,
		token: plaintext, hash: hash, prefix: prefix, autoMinted: true,
	}, nil
}

// reconcileAgentMemoryCredentialsForOrg runs the org-scoped sweep
// unconditionally. It revokes managed tokens whose agent is missing, foreign,
// soft-deleted, or archived and deletes sealed rows not backed by an active
// managed token for an active, paused, or suspended agent.
func reconcileAgentMemoryCredentialsForOrg(
	ctx context.Context,
	tx *sql.Tx,
	orgID uuid.UUID,
) (agentMemorySweepCounts, error) {
	var counts agentMemorySweepCounts
	if err := tx.QueryRowContext(ctx, reconcileAgentMemoryCredentialsSQL,
		orgID.String(),
	).Scan(&counts.revoked, &counts.deleted); err != nil {
		return agentMemorySweepCounts{}, fmt.Errorf("reconcile per-agent memory credentials: %w", err)
	}
	return counts, nil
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
	key   memoryCredentialKey
}

func reconcileAgentMemoryEntries(
	r agentMemoryReconciler,
	entries []preparedAgentMemoryCredential,
) (agentMemoryCounts, error) {
	var counts agentMemoryCounts
	for _, entry := range entries {
		skipped, err := reconcileAgentMemoryCredential(r, entry)
		if err != nil {
			return agentMemoryCounts{}, err
		}
		if skipped {
			counts.skipped++
		} else {
			counts.managed++
		}
	}
	return counts, nil
}

// reconcileAgentMemoryCredential reconciles one map entry: it writes the
// managed token through bootstrap_upsert_agent_memory_token, seals the token
// under the canonical AAD with the returned token id, and writes the sealed row
// through bootstrap_upsert_agent_memory_credential. Nothing here logs or echoes
// the token, key, or ciphertext.
func reconcileAgentMemoryCredential(
	r agentMemoryReconciler,
	entry preparedAgentMemoryCredential,
) (bool, error) {
	var outcome string
	var tokenID uuid.NullUUID
	if err := r.tx.QueryRowContext(r.ctx, upsertAgentMemoryTokenSQL,
		entry.orgID.String(), entry.agentID.String(), entry.hash, entry.prefix,
		int64(permissions.MemoryRead|permissions.MemoryWrite),
	).Scan(&outcome, &tokenID); err != nil {
		return false, fmt.Errorf("write per-agent memory service token: %w", err)
	}
	skipped, err := agentMemoryTokenOutcome(outcome, entry, r.orgID)
	if err != nil || skipped {
		return skipped, err
	}
	if !tokenID.Valid {
		return false, fmt.Errorf(
			"write per-agent memory service token: outcome %q returned no token id", outcome,
		)
	}
	sealed, err := sealAgentMemoryCredential(entry, r.orgID, tokenID.UUID, r.key)
	if err != nil {
		return false, fmt.Errorf(
			"seal per-agent memory credential for agent %s: %w", entry.agentID, err,
		)
	}
	return writeAgentMemoryCredential(r, entry, tokenID.UUID, sealed)
}

// sealAgentMemoryCredential seals the plaintext token with the KEK using the
// canonical AAD bound to (keyID, tokenID, org, agent, prefix).
func sealAgentMemoryCredential(
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
	tokenID uuid.UUID,
	key memoryCredentialKey,
) (crypto.SealedBlob, error) {
	return crypto.SealAgentMemoryCredential(crypto.AgentMemoryCredentialSealRequest{
		Master: key.master,
		Binding: crypto.AgentMemoryCredentialBinding{
			KeyID:       key.keyID,
			TokenID:     tokenID.String(),
			OrgID:       orgID.String(),
			AgentID:     entry.agentID.String(),
			TokenPrefix: entry.prefix,
		},
		Token: entry.token,
	})
}

func writeAgentMemoryCredential(
	r agentMemoryReconciler,
	entry preparedAgentMemoryCredential,
	tokenID uuid.UUID,
	sealed crypto.SealedBlob,
) (bool, error) {
	var outcome string
	var credentialTokenID uuid.NullUUID
	if err := r.tx.QueryRowContext(r.ctx, upsertAgentMemoryCredentialSQL,
		tokenID.String(), r.orgID.String(), entry.agentID.String(),
		r.key.keyID, sealed.WrappedDEK, sealed.Ciphertext,
	).Scan(&outcome, &credentialTokenID); err != nil {
		return false, fmt.Errorf("write per-agent memory credential: %w", err)
	}
	return agentMemoryCredentialOutcome(outcome, entry, r.orgID)
}

// agentMemoryTokenOutcome maps bootstrap_upsert_agent_memory_token to the
// operator-facing error. Inactive agents are a non-fatal skipped entry:
// archived/soft-deleted agents were revoked/deleted by the definer, while
// paused/suspended agents keep their managed row and sealed credential.
func agentMemoryTokenOutcome(
	outcome string,
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
) (bool, error) {
	switch outcome {
	case outcomeInserted, outcomeUpdated:
		return false, nil
	case outcomeAgentInactive:
		return true, nil
	case outcomeOrgMissing:
		return false, fmt.Errorf(
			"organization %s is missing or soft-deleted; cannot bind per-agent memory credentials",
			orgID,
		)
	case outcomeAgentInvalid:
		return false, fmt.Errorf(
			"%s names agent %s, which is not an active agent in organization %s",
			memoryCredentialSourceLabel(entry), entry.agentID, orgID,
		)
	case outcomePrefixConflict:
		return false, fmt.Errorf(
			"%s token is already bound to another token; use a fresh value",
			memoryCredentialSourceLabel(entry),
		)
	case outcomeRevokedRefused:
		if entry.autoMinted {
			// An auto-minted token is re-minted on every run; a revoked managed
			// row stays revoked (never reactivated), and bootstrap reports the
			// skip instead of aborting. An explicit map entry still fails.
			return true, nil
		}
		return false, fmt.Errorf(
			"memory-agent-service token for agent %s is revoked; refusing to reactivate it; "+
				"delete the revoked managed row(s) and then issue a new token (see RUNBOOK-credential-rotation.md)",
			entry.agentID,
		)
	default:
		return false, fmt.Errorf("write per-agent memory service token: unrecognised outcome %q", outcome)
	}
}

// memoryCredentialSourceLabel names the credential source in operator-facing
// errors without echoing its token or any secret material.
func memoryCredentialSourceLabel(entry preparedAgentMemoryCredential) string {
	if entry.autoMinted {
		return "auto-minted default agent memory token"
	}
	return fmt.Sprintf("%s entry %d", memoryCredentialsEnvVar, entry.index)
}

// agentMemoryCredentialOutcome maps
// bootstrap_upsert_agent_memory_credential to the operator-facing error.
func agentMemoryCredentialOutcome(
	outcome string,
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
) (bool, error) {
	switch outcome {
	case outcomeInserted, outcomeUpdated:
		return false, nil
	case outcomeAgentInactive:
		return true, nil
	case outcomeTokenInvalid:
		return false, fmt.Errorf(
			"memory-agent-service token for agent %s in organization %s is no longer valid; "+
				"refusing to write its sealed credential",
			entry.agentID, orgID,
		)
	case outcomeOrgMissing:
		return false, fmt.Errorf(
			"organization %s is missing or soft-deleted; cannot bind per-agent memory credentials",
			orgID,
		)
	default:
		return false, fmt.Errorf("write per-agent memory credential: unrecognised outcome %q", outcome)
	}
}
