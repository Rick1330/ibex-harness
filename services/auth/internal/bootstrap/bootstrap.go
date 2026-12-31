// Package bootstrap creates the first v1-single-node organization, owner user,
// default agent, allow-all model policy, and a bootstrap PAT in one transaction.
// The model policy is written by the organization definer, in the same statement
// that creates the organization, so it cannot be installed into a tenant that
// already exists. It is idempotent per organization slug, never rotates the PAT,
// and reconciles the scoped memory service token without reactivating a revoked
// row.
package bootstrap

import (
	"context"
	stdcrypto "crypto/sha256"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"

	// Register the PostgreSQL driver for database/sql.
	_ "github.com/lib/pq"
)

const (
	defaultOrgName    = "IBEX Harness"
	defaultOrgSlug    = "ibex"
	defaultUserEmail  = "owner@ibex.local"
	defaultUserName   = "Owner"
	defaultAgentName  = "Default Agent"
	defaultAgentSlug  = "default"
	defaultPATName    = "Bootstrap PAT"
	bootstrapTimeout  = 30 * time.Second
	postgresPingLimit = 10 * time.Second

	bootstrapErrorFormat = "ibex-bootstrap: %v\n"
	bootstrapBanner      = "======================================================================\n"
	bootstrapRule        = "----------------------------------------------------------------------\n"

	// guardLockKey is the advisory-lock key that serialises the
	// second-organization decision. 0x69626578_626f6f74 spells "ibexboot" in
	// ASCII: a fixed, documented key every bootstrap process derives the same
	// way, so no coordinator or configuration can disagree about it.
	guardLockKey int64 = 0x69626578_626f6f74
)

var (
	// slugPattern and emailPattern mirror the CHECK constraints in
	// 000002_organizations / 000007_create_agents and 000006_create_users.
	slugPattern  = regexp.MustCompile(`^[a-z0-9-]+$`)
	emailPattern = regexp.MustCompile(`^[^@]+@[^@]+\.[^@]+$`)
)

// bootstrapConfig is the complete input set. Every field except PostgresDSN
// has a default, so an operator only has to supply a DSN.
type bootstrapConfig struct {
	PostgresDSN string
	OrgName     string
	OrgSlug     string
	UserEmail   string
	UserName    string
	AgentName   string
	AgentSlug   string
	PATName     string
	// PATFile is where the one-time admin PAT is written. It is required: the
	// command never prints the credential, because a container or CI log would
	// retain it.
	PATFile string
	// MemoryToken is an optional PAT-shaped service token the memory service
	// accepts for internal context/worker calls. It is inserted as a
	// type=service_token row with MemoryRead|MemoryWrite.
	MemoryToken string
	// MemoryCredentials is the optional strict JSON list of per-org/per-agent
	// memory service tokens (IBEX_BOOTSTRAP_MEMORY_CREDENTIALS). Each entry is
	// reconciled as its own type=service_token/name=memory-agent-service row
	// bound to the named agent in the bootstrapped organization.
	MemoryCredentials string
	// MemoryCredentialKey is the base64-encoded 32-byte KEK that seals each
	// per-agent memory credential. It is required only when MemoryCredentials
	// has entries and is never logged or echoed in an error.
	MemoryCredentialKey string
	// MemoryCredentialKeyID identifies the KEK version recorded on sealed rows.
	MemoryCredentialKeyID string
	// agentMemoryCredentials holds the validated entries and their precomputed
	// prefixes/Argon2id hashes. It is a pointer so bootstrapConfig stays
	// comparable for the unit tests.
	agentMemoryCredentials *memoryCredentialSet
	// AuthLifecycleToken and AuthIssueToken are the per-org API-to-AuthService
	// service credentials (ADR-0103). When set, both are required, distinct, and
	// at least token.MinServiceCredentialBytes; only their SHA-256 digests are
	// written, one row per purpose bound to the bootstrapped organization.
	AuthLifecycleToken string
	AuthIssueToken     string
	// AllowSecondOrg is the operator's explicit statement that a second owner
	// credential on an installation that already has an organization is
	// intended. Without it the command refuses, because a rerun with a different
	// IBEX_BOOTSTRAP_ORG_SLUG is far more likely to be a mistake than a
	// deliberate second tenant.
	AllowSecondOrg bool
}

type bootstrapResult struct {
	AlreadyBootstrapped      bool
	OrgID                    uuid.UUID
	UserID                   uuid.UUID
	AgentID                  uuid.UUID
	PAT                      string
	PATPath                  string
	MemoryTokenManaged       bool
	AgentMemoryTokensManaged int
	// AgentMemoryTokensSkipped counts map entries whose agent is inactive. An
	// archived or soft-deleted agent loses its managed rows; a paused or
	// suspended agent keeps them and the run continues.
	AgentMemoryTokensSkipped int
	// AgentMemoryCredentialsRevoked and AgentMemoryCredentialsDeleted are the
	// org-scoped sweep counts from bootstrap_reconcile_agent_memory_credentials.
	AgentMemoryCredentialsRevoked int
	AgentMemoryCredentialsDeleted int
	AuthCredsManaged              bool
}

// The input structs keep the SQL helpers below four arguments (including the
// context and transaction) so the Code Health complexity budget holds.

type orgInput struct {
	id  uuid.UUID
	cfg bootstrapConfig
}

type identityInput struct {
	orgID uuid.UUID
	cfg   bootstrapConfig
}

type tokenInput struct {
	orgID   uuid.UUID
	userID  uuid.UUID
	agentID uuid.UUID
	name    string
}

type serviceTokenInput struct {
	orgID  uuid.UUID
	bearer string
}

// subjectIDs are the organization's current owner and default agent. Either may
// be absent, which callers must not treat as a usable binding.
type subjectIDs struct {
	owner uuid.NullUUID
	agent uuid.NullUUID
}

// The definer statements. Migration 000069 moved every write behind a
// SECURITY DEFINER function owned by ibex_service, because 000063's tenant
// policy admits current_user = 'ibex_service' and ibex_service is NOBYPASSRLS:
// a bootstrap process that pins the least-privilege ibex_bootstrap login holds
// no table privilege at all. Each definer returns data, or a named outcome,
// rather than raising a business error, so the operator-facing text stays here.
const (
	// upsertOrganizationSQL creates the organization and, on the created branch,
	// its allow-all model policy and epoch. Both are written by this one definer:
	// the policy belongs to the moment of creation, so a caller that names an
	// existing slug receives created = false and no policy row.
	upsertOrganizationSQL = `
		SELECT created, org_id, deleted_at
		FROM ibex_core.bootstrap_upsert_organization($1, $2, $3)`
	// guardLockSQL takes the installation-wide advisory lock the second-org
	// guard holds for the rest of its transaction, so its read-and-decide cannot
	// interleave with another bootstrap. pg_advisory_xact_lock returns void and
	// blocks until the lock is held, so the row proves only that the statement
	// ran; the value is scanned to keep the call a QueryRow rather than an Exec
	// that the write-counting fault harness cannot tell apart from a write.
	guardLockSQL = `SELECT true AS held FROM pg_advisory_xact_lock($1)`
	// listOrganizationSlugsSQL is the installation inventory the second-org
	// guard reads (000077). One column, non-deleted organizations only.
	listOrganizationSlugsSQL = `
		SELECT slug
		FROM ibex_core.bootstrap_list_org_slugs()`
	// lockOrganizationSQL returns whether a non-deleted row was locked.
	lockOrganizationSQL = `SELECT ibex_core.bootstrap_lock_organization($1)`
	lookupSubjectsSQL   = `
		SELECT owner_id, agent_id
		FROM ibex_core.bootstrap_lookup_subjects($1)`
	createIdentitySQL = `
		SELECT user_id, agent_id
		FROM ibex_core.bootstrap_create_identity($1, $2, $3, $4, $5, $6, $7)`
	// insertPATSQL returns the token id Go already generated; it is not read.
	insertPATSQL          = `SELECT ibex_core.bootstrap_insert_pat($1, $2, $3, $4, $5, $6, $7, $8)`
	upsertServiceTokenSQL = `
		SELECT outcome, token_id
		FROM ibex_core.bootstrap_upsert_service_token($1, $2, $3, $4)`
	upsertServiceCredentialSQL = `
		SELECT outcome, credential_id::text
		FROM ibex_core.bootstrap_upsert_service_credential($1::uuid, $2, $3::bytea)`
	upsertAgentMemoryTokenSQL = `
		SELECT outcome, token_id
		FROM ibex_core.bootstrap_upsert_agent_memory_token($1::uuid, $2::uuid, $3, $4, $5::bigint)`
	upsertAgentMemoryCredentialSQL = `
		SELECT outcome, credential_token_id
		FROM ibex_core.bootstrap_upsert_agent_memory_credential($1::uuid, $2::uuid, $3::uuid, $4, $5::bytea, $6::bytea)`
	reconcileAgentMemoryCredentialsSQL = `
		SELECT revoked_count, deleted_credentials
		FROM ibex_core.bootstrap_reconcile_agent_memory_credentials($1::uuid)`
)

// The named outcomes bootstrap_upsert_service_credential reports.
const (
	credentialOutcomeInserted       = "inserted"
	credentialOutcomeUnchanged      = "unchanged"
	credentialOutcomeRotated        = "rotated"
	credentialOutcomeHashConflict   = "hash_conflict"
	credentialOutcomeRevokedRefused = "revoked_refused"
	credentialOutcomeOrgMissing     = "org_missing"
)

// The named outcomes bootstrap_upsert_service_token reports.
const (
	// outcomeInserted means no managed row existed and one was created.
	outcomeInserted = "inserted"
	// outcomeUpdated means the managed row was re-bound to the new value.
	outcomeUpdated = "updated"
	// outcomePrefixConflict means another organization owns the prefix.
	outcomePrefixConflict = "prefix_conflict"
	// outcomeRevokedRefused means the managed row is revoked and must stay so.
	outcomeRevokedRefused = "revoked_refused"
)

// The extra named outcomes bootstrap_upsert_agent_memory_token and
// bootstrap_upsert_agent_memory_credential report for a missing organization,
// an invalid agent, an inactive agent (paused, suspended, archived, deleted),
// or a token that no longer qualifies.
const (
	outcomeOrgMissing    = "org_missing"
	outcomeAgentInvalid  = "agent_invalid"
	outcomeAgentInactive = "agent_inactive"
	outcomeTokenInvalid  = "token_invalid"
)

// Run executes the bootstrap command and returns a process exit code.
func Run(stdout, stderr io.Writer, getenv func(string) string) int {
	cfg, err := loadBootstrapConfig(getenv)
	if err != nil {
		writef(stderr, bootstrapErrorFormat, err)
		return 1
	}

	db, err := sql.Open("postgres", cfg.PostgresDSN)
	if err != nil {
		writef(stderr, "ibex-bootstrap: open postgres: %v\n", err)
		return 1
	}
	defer func() { _ = db.Close() }()

	pingCtx, cancel := context.WithTimeout(context.Background(), postgresPingLimit)
	defer cancel()
	if err := db.PingContext(pingCtx); err != nil {
		writef(stderr, "ibex-bootstrap: connect postgres: %v\n", err)
		return 1
	}

	result, err := bootstrap(context.Background(), db, cfg)
	if err != nil {
		writef(stderr, bootstrapErrorFormat, err)
		return 1
	}
	if err := printBootstrapResult(stdout, result); err != nil {
		writef(stderr, "ibex-bootstrap: write summary: %v\n", err)
		return 1
	}
	return 0
}

// deliverBootstrapPAT writes the one-time PAT before the transaction commits.
// A delivery failure therefore rolls back the whole identity, so a rerun issues
// a fresh PAT instead of leaving an organization whose only credential was
// lost. A commit failure after the write leaves an unusable file that the next
// run overwrites.
func deliverBootstrapPAT(cfg bootstrapConfig, result bootstrapResult) (bootstrapResult, error) {
	if result.PAT == "" {
		return result, nil
	}
	if err := writeRestrictedFile(cfg.PATFile, result.PAT); err != nil {
		return result, fmt.Errorf(
			"could not write the admin PAT to %q before commit: %w", cfg.PATFile, err,
		)
	}
	result.PATPath = cfg.PATFile
	return result, nil
}

// discardPublishedFile removes a PAT that could not be made durable. A failed
// removal is reported separately so the operator knows a stale file remains.
func discardPublishedFile(path string, cause error) error {
	if err := removeFile(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("%w (and the published file %q could not be removed: %v)", cause, path, err)
	}
	return cause
}

// removeFile deletes a published PAT. It is a variable so the removal-failure
// path can be tested.
var removeFile = os.Remove

// syncDir flushes the directory entry after the rename. It is a variable so the
// failure path, which must not leave a retrievable credential, can be tested.
var syncDir = func(handle *os.File) error { return handle.Sync() }

// writeRestrictedFile creates the destination atomically with mode 0600.
//
// Writing a temporary file in the destination directory and renaming it means
// the final mode never depends on a pre-existing file (os.WriteFile would keep
// a 0644 file's permissions), and a symlink at the destination is replaced
// rather than followed.
func writeRestrictedFile(path, value string) error {
	dir := filepath.Dir(path)
	tmp, err := os.CreateTemp(dir, ".ibex-secret-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	defer func() { _ = os.Remove(tmpName) }()

	// os.CreateTemp creates the file with mode 0600. Writing here and renaming
	// below means a pre-existing 0644 destination is replaced, not reused.
	if _, err := tmp.WriteString(value + "\n"); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return err
	}
	dirHandle, err := os.Open(dir)
	if err != nil {
		return discardPublishedFile(path, err)
	}
	defer func() { _ = dirHandle.Close() }()
	if err := syncDir(dirHandle); err != nil {
		// The rename already published the file. Remove it so a failed delivery
		// cannot leave a credential the rolled-back transaction never issued.
		return discardPublishedFile(path, fmt.Errorf(
			"sync the PAT directory %q: %w (the filesystem must support directory fsync)", dir, err,
		))
	}
	return nil
}

// loadBootstrapConfig reads and validates the bootstrap inputs.
func loadBootstrapConfig(getenv func(string) string) (bootstrapConfig, error) {
	cfg := bootstrapConfig{
		PostgresDSN:         strings.TrimSpace(getenv("POSTGRES_DSN")),
		OrgName:             envOrDefault(getenv, "IBEX_BOOTSTRAP_ORG_NAME", defaultOrgName),
		OrgSlug:             envOrDefault(getenv, "IBEX_BOOTSTRAP_ORG_SLUG", defaultOrgSlug),
		UserEmail:           envOrDefault(getenv, "IBEX_BOOTSTRAP_USER_EMAIL", defaultUserEmail),
		UserName:            envOrDefault(getenv, "IBEX_BOOTSTRAP_USER_NAME", defaultUserName),
		AgentName:           envOrDefault(getenv, "IBEX_BOOTSTRAP_AGENT_NAME", defaultAgentName),
		AgentSlug:           envOrDefault(getenv, "IBEX_BOOTSTRAP_AGENT_SLUG", defaultAgentSlug),
		PATName:             envOrDefault(getenv, "IBEX_BOOTSTRAP_PAT_NAME", defaultPATName),
		PATFile:             strings.TrimSpace(getenv("IBEX_BOOTSTRAP_PAT_FILE")),
		MemoryToken:         strings.TrimSpace(getenv("IBEX_MEMORY_API_TOKEN")),
		MemoryCredentials:   strings.TrimSpace(getenv(memoryCredentialsEnvVar)),
		MemoryCredentialKey: strings.TrimSpace(getenv(memoryCredentialKeyEnvVar)),
		MemoryCredentialKeyID: envOrDefault(
			getenv, memoryCredentialKeyIDEnvVar, defaultMemoryCredentialKeyID,
		),
		AuthLifecycleToken: strings.TrimSpace(getenv("IBEX_AUTH_LIFECYCLE_TOKEN")),
		AuthIssueToken:     strings.TrimSpace(getenv("IBEX_AUTH_ISSUE_TOKEN")),

		AllowSecondOrg: envBool(getenv, "IBEX_BOOTSTRAP_ALLOW_SECOND_ORG"),
	}
	if err := cfg.validate(); err != nil {
		return bootstrapConfig{}, err
	}
	return cfg, nil
}

func envOrDefault(getenv func(string) string, key, fallback string) string {
	if value := strings.TrimSpace(getenv(key)); value != "" {
		return value
	}
	return fallback
}

// envBool reads a flag that widens what the command may do. Only "true" enables
// it: a typo, an empty value, or any other spelling leaves the guard armed,
// which is the safe direction for a permission.
func envBool(getenv func(string) string, key string) bool {
	return strings.EqualFold(strings.TrimSpace(getenv(key)), "true")
}

func (c *bootstrapConfig) validate() error {
	if err := c.validateIdentity(); err != nil {
		return err
	}
	return c.validateOutput()
}

// validateIdentity checks the values that become database rows.
func (c *bootstrapConfig) validateIdentity() error {
	if c.PostgresDSN == "" {
		return errors.New("POSTGRES_DSN is required")
	}
	if !slugPattern.MatchString(c.OrgSlug) {
		return fmt.Errorf("IBEX_BOOTSTRAP_ORG_SLUG %q must match %s", c.OrgSlug, slugPattern)
	}
	if !slugPattern.MatchString(c.AgentSlug) {
		return fmt.Errorf("IBEX_BOOTSTRAP_AGENT_SLUG %q must match %s", c.AgentSlug, slugPattern)
	}
	if !emailPattern.MatchString(c.UserEmail) {
		return fmt.Errorf("IBEX_BOOTSTRAP_USER_EMAIL %q must match %s", c.UserEmail, emailPattern)
	}
	if c.MemoryToken != "" {
		if _, err := token.ParsePAT(c.MemoryToken); err != nil {
			return fmt.Errorf(
				"IBEX_MEMORY_API_TOKEN must be a PAT-shaped ibex_pat_<uuid>_<secret> value: %w",
				err,
			)
		}
	}
	if err := validateBootstrapMemoryCredentials(c); err != nil {
		return err
	}
	return validateBootstrapAuthTokens(*c)
}

// validateBootstrapMemoryCredentials parses the per-agent memory credential
// map and stores the entries for the run path. No entry token may repeat the
// legacy single memory token: one bearer cannot be bound to two subjects.
func validateBootstrapMemoryCredentials(c *bootstrapConfig) error {
	entries, err := parseMemoryCredentials(c.MemoryCredentials, memoryCredentialsEnvVar)
	if err != nil {
		return err
	}
	if err := validateMemoryTokensDifferFromLegacy(entries, c.MemoryToken); err != nil {
		return err
	}
	key, err := resolveMemoryCredentialKey(
		c.MemoryCredentialKey, c.MemoryCredentialKeyID, len(entries) > 0,
	)
	if err != nil {
		return err
	}
	storeAgentMemoryCredentialSet(c, entries, key)
	return nil
}

func validateMemoryTokensDifferFromLegacy(
	entries []memoryCredentialEntry,
	legacyToken string,
) error {
	for index, entry := range entries {
		if collidesWithLegacyMemoryToken(entry.token, legacyToken) {
			return fmt.Errorf(
				"%s entry %d token must differ from IBEX_MEMORY_API_TOKEN",
				memoryCredentialsEnvVar, index,
			)
		}
	}
	return nil
}

func storeAgentMemoryCredentialSet(
	c *bootstrapConfig,
	entries []memoryCredentialEntry,
	key memoryCredentialKey,
) {
	if len(entries) > 0 || key.configured {
		c.agentMemoryCredentials = &memoryCredentialSet{entries: entries, key: key}
		return
	}
	c.agentMemoryCredentials = nil
}

// validateBootstrapAuthTokens enforces the per-org AuthService credential
// contract before any row is written: both values or neither, distinct, and
// each a high-entropy value of at least the credential entropy floor. The
// values are never included in the error.
func validateBootstrapAuthTokens(c bootstrapConfig) error {
	lifecycle := strings.TrimSpace(c.AuthLifecycleToken)
	issue := strings.TrimSpace(c.AuthIssueToken)
	if lifecycle == "" && issue == "" {
		return nil
	}
	if lifecycle == "" || issue == "" {
		return errors.New("IBEX_AUTH_LIFECYCLE_TOKEN and IBEX_AUTH_ISSUE_TOKEN must be set together")
	}
	if lifecycle == issue {
		return errors.New("IBEX_AUTH_LIFECYCLE_TOKEN and IBEX_AUTH_ISSUE_TOKEN must differ; one value cannot hold both authorities")
	}
	for _, credential := range []struct{ label, value string }{
		{"IBEX_AUTH_LIFECYCLE_TOKEN", lifecycle},
		{"IBEX_AUTH_ISSUE_TOKEN", issue},
	} {
		if err := checkBootstrapAuthCredentialSize(credential.label, credential.value); err != nil {
			return err
		}
	}
	return nil
}

// bootstrapAuthCredentialChars matches what gRPC text metadata can carry:
// printable ASCII without spaces. The value is sent as x-ibex-service-token.
var bootstrapAuthCredentialChars = regexp.MustCompile(`^[!-~]+$`)

func checkBootstrapAuthCredentialSize(label, value string) error {
	if len(value) < token.MinServiceCredentialBytes {
		return fmt.Errorf("%s must be at least %d bytes", label, token.MinServiceCredentialBytes)
	}
	if len(value) > token.MaxServiceCredentialBytes {
		return fmt.Errorf("%s must be at most %d bytes", label, token.MaxServiceCredentialBytes)
	}
	if !bootstrapAuthCredentialChars.MatchString(value) {
		return fmt.Errorf("%s must be printable ASCII without spaces (gRPC metadata)", label)
	}
	return nil
}

// validateOutput checks that the credential can be delivered before any row is
// committed.
func (c bootstrapConfig) validateOutput() error {
	if c.PATFile == "" {
		return errors.New(
			"IBEX_BOOTSTRAP_PAT_FILE is required: the admin PAT is written to a file, never to stdout",
		)
	}
	info, err := os.Stat(filepath.Dir(c.PATFile))
	if err != nil || !info.IsDir() {
		return fmt.Errorf("IBEX_BOOTSTRAP_PAT_FILE %q must name a file in an existing directory", c.PATFile)
	}
	return nil
}

// bootstrapPermissions is the exact bootstrap PAT grant:
// Admin | SecretUse | OperatorMetadataRead.
func bootstrapPermissions() int64 {
	return permissions.Admin | permissions.SecretUse | permissions.OperatorMetadataRead
}

// bootstrap runs the identity, policy, PAT, and memory-token writes in one
// transaction. Every statement is a SECURITY DEFINER call, so the command needs
// no table privilege and no tenant GUC: inside the definer current_user is
// ibex_service, which the tenant policy admits.
//
// The 30-second DB timeout starts after prepareAgentMemoryCredentials has
// finished hashing the per-agent map, so a large map's Argon2id work cannot
// consume the transaction budget before the first SQL statement.
func bootstrap(ctx context.Context, db *sql.DB, cfg bootstrapConfig) (bootstrapResult, error) {
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		return bootstrapResult{}, err
	}
	cfg.agentMemoryCredentials = prepared

	ctx, cancel := context.WithTimeout(ctx, bootstrapTimeout)
	defer cancel()

	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return bootstrapResult{}, fmt.Errorf("begin bootstrap transaction: %w", err)
	}
	defer func() { _ = tx.Rollback() }()

	result, err := bootstrapInTx(ctx, tx, cfg)
	if err != nil {
		return bootstrapResult{}, err
	}
	result, err = deliverBootstrapPAT(cfg, result)
	if err != nil {
		return bootstrapResult{}, err
	}
	if err := tx.Commit(); err != nil {
		return bootstrapResult{}, fmt.Errorf("commit bootstrap transaction: %w", err)
	}
	return result, nil
}

// bootstrapInTx decides between a first-run identity and an existing-org
// reconcile. It never creates a second organization or rotates the PAT, and it
// refuses outright when the installation already has a different organization.
func bootstrapInTx(ctx context.Context, tx *sql.Tx, cfg bootstrapConfig) (bootstrapResult, error) {
	if err := guardSecondOrganization(ctx, tx, cfg); err != nil {
		return bootstrapResult{}, err
	}
	orgID := uuid.New()
	result, err := insertOrganization(ctx, tx, orgInput{id: orgID, cfg: cfg})
	if err != nil {
		return bootstrapResult{}, err
	}
	if result.AlreadyBootstrapped {
		return reconcileExisting(ctx, tx, cfg, result)
	}
	return createIdentity(ctx, tx, cfg, orgID)
}

// reconcileExisting updates the memory token and per-org auth credentials for
// an already-bootstrapped organization without touching its PAT.
func reconcileExisting(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	result bootstrapResult,
) (bootstrapResult, error) {
	memoryManaged, err := reconcileOptionalMemoryToken(ctx, tx, cfg, result.OrgID)
	if err != nil {
		return bootstrapResult{}, err
	}
	agentMemory, err := reconcileOptionalAgentMemoryCredentials(ctx, tx, cfg, result.OrgID)
	if err != nil {
		return bootstrapResult{}, err
	}
	autoMinted, err := reconcileAutoMintedDefaultAgentForOrg(ctx, tx, cfg, result.OrgID)
	if err != nil {
		return bootstrapResult{}, err
	}
	agentMemory.managed += autoMinted.managed
	agentMemory.skipped += autoMinted.skipped
	sweep, err := reconcileAgentMemoryCredentialsForOrg(ctx, tx, result.OrgID)
	if err != nil {
		return bootstrapResult{}, err
	}
	authManaged, err := reconcileOptionalAuthCredentials(ctx, tx, cfg, result.OrgID)
	if err != nil {
		return bootstrapResult{}, err
	}
	result.MemoryTokenManaged = memoryManaged
	result.AgentMemoryTokensManaged = agentMemory.managed
	result.AgentMemoryTokensSkipped = agentMemory.skipped
	result.AgentMemoryCredentialsRevoked = sweep.revoked
	result.AgentMemoryCredentialsDeleted = sweep.deleted
	result.AuthCredsManaged = authManaged
	return result, nil
}

// reconcileOptionalMemoryToken reconciles the memory token only when the
// operator supplied one.
func reconcileOptionalMemoryToken(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (bool, error) {
	if cfg.MemoryToken == "" {
		return false, nil
	}
	if err := reconcileServiceToken(ctx, tx, orgID, cfg.MemoryToken); err != nil {
		return false, err
	}
	return true, nil
}

// reconcileOptionalAuthCredentials writes the per-org auth credential digests
// only when the operator supplied them.
func reconcileOptionalAuthCredentials(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (bool, error) {
	if cfg.AuthLifecycleToken == "" {
		return false, nil
	}
	if err := reconcileAuthCredentials(ctx, tx, orgID, cfg); err != nil {
		return false, err
	}
	return true, nil
}

// guardSecondOrganization refuses to mint an owner credential for a slug the
// installation does not already have.
//
// The decision is serialised across processes by holdGuardLock: the guard is
// only correct if nothing can create an organization between the inventory read
// and this transaction's own insert. Two concurrent first runs on a fresh
// installation would otherwise both read an empty inventory and both mint an
// owner credential, which is the exact outcome the guard exists to prevent.
//
// The guard exists because the command is idempotent per slug, not per
// installation: before it, a rerun with a different IBEX_BOOTSTRAP_ORG_SLUG
// created a second organization, a second owner user, and a second admin PAT on
// an installation that already had all three. Reusing the existing slug is
// still allowed (that is the reconcile path), and so is creating the first
// organization on a fresh database.
func guardSecondOrganization(ctx context.Context, tx *sql.Tx, cfg bootstrapConfig) error {
	if err := holdGuardLock(ctx, tx); err != nil {
		return err
	}
	slugs, err := listOrganizationSlugs(ctx, tx)
	if err != nil {
		return err
	}
	if len(slugs) == 0 || cfg.AllowSecondOrg {
		return nil
	}
	for _, slug := range slugs {
		if slug == cfg.OrgSlug {
			return nil
		}
	}
	return fmt.Errorf(
		"refusing to create organization %q: this installation already has %s; "+
			"rerun with that IBEX_BOOTSTRAP_ORG_SLUG to reconcile it, or set "+
			"IBEX_BOOTSTRAP_ALLOW_SECOND_ORG=true if a second owner credential is intended",
		cfg.OrgSlug, describeSlugs(slugs),
	)
}

// holdGuardLock serialises the guard's read-and-decide for the rest of the
// transaction.
//
// A row lock cannot close the window: on a fresh installation there is no
// organization row to lock, and the two runs that race are exactly the ones that
// see an empty table. An advisory lock on a fixed key needs no row, is released
// at commit or rollback (so a killed run cannot leave the installation locked),
// and needs no table privilege, which the ibex_bootstrap login does not hold.
// The lock is held until commit, including the Argon2id hashing in the identity
// and token writes below; that is milliseconds, and the alternative is a window
// that mints a second owner credential.
func holdGuardLock(ctx context.Context, tx *sql.Tx) error {
	var held bool
	if err := tx.QueryRowContext(ctx, guardLockSQL, guardLockKey).Scan(&held); err != nil {
		return fmt.Errorf("lock bootstrap guard: %w", err)
	}
	if !held {
		// Unreachable with pg_advisory_xact_lock, which always returns a row once
		// it holds the lock. Reported as a failure anyway: a driver or SQL change
		// that silently skipped the serialisation must not read as a decision.
		return errors.New("lock bootstrap guard: the advisory lock was not acquired")
	}
	return nil
}

// listOrganizationSlugs reads the installation's non-deleted organization slugs
// through the bootstrap definer (000077). The login holds no table privilege, so
// this read is the only way the command can see another tenant at all.
func listOrganizationSlugs(ctx context.Context, tx *sql.Tx) ([]string, error) {
	rows, err := tx.QueryContext(ctx, listOrganizationSlugsSQL)
	if err != nil {
		return nil, fmt.Errorf("list organizations: %w", err)
	}
	defer func() { _ = rows.Close() }()

	var slugs []string
	for rows.Next() {
		var slug string
		if err := rows.Scan(&slug); err != nil {
			return nil, fmt.Errorf("list organizations: %w", err)
		}
		slugs = append(slugs, slug)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("list organizations: %w", err)
	}
	return slugs, nil
}

// describeSlugs names the existing organizations for the refusal text. Slugs are
// operator-chosen names, not secrets, and quoting them keeps an empty or
// whitespace slug visible instead of dropping it from the message.
func describeSlugs(slugs []string) string {
	quoted := make([]string, 0, len(slugs))
	for _, slug := range slugs {
		quoted = append(quoted, strconv.Quote(slug))
	}
	if len(quoted) == 1 {
		return "organization " + quoted[0]
	}
	return "organizations " + strings.Join(quoted, ", ")
}

// createIdentity writes the first-run user, agent, PAT, and memory token. The
// allow-all model policy is not written here: insertOrganization writes it in
// the statement that created the organization.
func createIdentity(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (bootstrapResult, error) {
	if len(cfg.preparedMemoryCredentials()) > 0 {
		return bootstrapResult{}, fmt.Errorf(
			"%s requires an existing organization; run bootstrap once, then add entries "+
				"using the organization id and rerun", memoryCredentialsEnvVar,
		)
	}
	userID, agentID, err := insertIdentity(ctx, tx, identityInput{orgID: orgID, cfg: cfg})
	if err != nil {
		return bootstrapResult{}, err
	}
	plaintext, err := insertToken(ctx, tx, tokenInput{
		orgID: orgID, userID: userID, agentID: agentID, name: cfg.PATName,
	})
	if err != nil {
		return bootstrapResult{}, err
	}
	creds, err := writeIdentityCredentials(ctx, tx, identityCredentialInput{
		cfg: cfg, orgID: orgID, agentID: agentID,
	})
	if err != nil {
		return bootstrapResult{}, err
	}
	return bootstrapResult{
		OrgID: orgID, UserID: userID, AgentID: agentID,
		PAT: plaintext, MemoryTokenManaged: creds.memoryManaged,
		AgentMemoryTokensManaged:      creds.autoMinted.managed,
		AgentMemoryTokensSkipped:      creds.autoMinted.skipped,
		AgentMemoryCredentialsRevoked: creds.sweep.revoked,
		AgentMemoryCredentialsDeleted: creds.sweep.deleted,
		AuthCredsManaged:              creds.authManaged,
	}, nil
}

type identityCredentialInput struct {
	cfg     bootstrapConfig
	orgID   uuid.UUID
	agentID uuid.UUID
}

type identityCredentialResult struct {
	memoryManaged bool
	autoMinted    agentMemoryCounts
	sweep         agentMemorySweepCounts
	authManaged   bool
}

func writeIdentityCredentials(
	ctx context.Context,
	tx *sql.Tx,
	in identityCredentialInput,
) (identityCredentialResult, error) {
	memoryManaged, err := writeOptionalMemoryToken(ctx, tx, in.cfg, in.orgID)
	if err != nil {
		return identityCredentialResult{}, err
	}
	autoMinted, err := reconcileAutoMintedDefaultAgent(
		agentMemoryReconciler{
			ctx: ctx, tx: tx, orgID: in.orgID, key: in.cfg.preparedMemoryCredentialKey(),
		},
		in.cfg,
		in.agentID,
	)
	if err != nil {
		return identityCredentialResult{}, err
	}
	sweep, err := reconcileAgentMemoryCredentialsForOrg(ctx, tx, in.orgID)
	if err != nil {
		return identityCredentialResult{}, err
	}
	authManaged, err := reconcileOptionalAuthCredentials(ctx, tx, in.cfg, in.orgID)
	if err != nil {
		return identityCredentialResult{}, err
	}
	return identityCredentialResult{
		memoryManaged: memoryManaged, autoMinted: autoMinted,
		sweep: sweep, authManaged: authManaged,
	}, nil
}

// writeOptionalMemoryToken writes the scoped memory token only when the
// operator supplied one.
func writeOptionalMemoryToken(
	ctx context.Context,
	tx *sql.Tx,
	cfg bootstrapConfig,
	orgID uuid.UUID,
) (bool, error) {
	if cfg.MemoryToken == "" {
		return false, nil
	}
	in := serviceTokenInput{orgID: orgID, bearer: cfg.MemoryToken}
	if err := writeServiceToken(ctx, tx, in); err != nil {
		return false, err
	}
	return true, nil
}

// reconcileServiceToken resolves the existing owner and agent and writes the
// scoped token without touching any PAT. It is used only for an already
// bootstrapped organization.
func reconcileServiceToken(ctx context.Context, tx *sql.Tx, orgID uuid.UUID, bearer string) error {
	locked, err := lockOrganization(ctx, tx, orgID)
	if err != nil {
		return fmt.Errorf("lock organization for memory token: %w", err)
	}
	if !locked {
		return fmt.Errorf(
			"lock organization for memory token: organization %s is missing or soft-deleted",
			orgID,
		)
	}
	subjects, err := lookupSubjects(ctx, tx, orgID)
	if err != nil {
		return fmt.Errorf("look up owner and agent for memory token: %w", err)
	}
	if !subjects.owner.Valid {
		return fmt.Errorf(
			"organization %s has no active owner; cannot bind the memory service token to a subject",
			orgID,
		)
	}
	if !subjects.agent.Valid {
		return fmt.Errorf(
			"organization %s has no active agent; create one before starting the profile, "+
				"otherwise the memory service token would be accepted for any agent",
			orgID,
		)
	}
	return writeServiceToken(ctx, tx, serviceTokenInput{orgID: orgID, bearer: bearer})
}

// lookupSubjects returns the organization's active owner and default agent.
func lookupSubjects(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) (subjectIDs, error) {
	var subjects subjectIDs
	if err := tx.QueryRowContext(ctx, lookupSubjectsSQL, orgID.String()).
		Scan(&subjects.owner, &subjects.agent); err != nil {
		return subjectIDs{}, err
	}
	return subjects, nil
}

// lockOrganization serializes memory-token reconciliation for one organization
// and reports whether a non-deleted row exists to reconcile.
func lockOrganization(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) (bool, error) {
	var locked bool
	if err := tx.QueryRowContext(ctx, lockOrganizationSQL, orgID.String()).Scan(&locked); err != nil {
		return false, err
	}
	return locked, nil
}

// writeServiceToken inserts or updates the org's scoped memory service token.
// The wire value is supplied by the operator/secret generator; only the
// Argon2id hash is stored. Updating an existing row makes rotation effective
// and invalidates the previous value.
//
// One definer performs the whole reconcile — prefix ownership, the managed-row
// find, the update or insert, and the duplicate revoke — and reports which
// branch it took, because the refusal text belongs to the operator, not to SQL.
func writeServiceToken(ctx context.Context, tx *sql.Tx, in serviceTokenInput) error {
	parsed, err := token.ParsePAT(in.bearer)
	if err != nil {
		return fmt.Errorf("parse memory service token: %w", err)
	}
	hash, err := crypto.HashToken(in.bearer, crypto.ProductionParams())
	if err != nil {
		return fmt.Errorf("hash memory service token: %w", err)
	}
	perms := permissions.MemoryRead | permissions.MemoryWrite
	var outcome string
	var tokenID uuid.NullUUID
	if err := tx.QueryRowContext(ctx, upsertServiceTokenSQL,
		in.orgID.String(), hash, parsed.Prefix, perms,
	).Scan(&outcome, &tokenID); err != nil {
		return fmt.Errorf("write memory service token: %w", err)
	}
	return serviceTokenOutcome(outcome, in.orgID)
}

// serviceTokenOutcome maps a definer outcome to the operator-facing error, or
// nil for the two outcomes that wrote the row the operator asked for.
func serviceTokenOutcome(outcome string, orgID uuid.UUID) error {
	switch outcome {
	case outcomeInserted, outcomeUpdated:
		return nil
	case outcomePrefixConflict:
		return errors.New(
			"the memory service token is already bound to another organization; " +
				"use a distinct IBEX_MEMORY_API_TOKEN",
		)
	case outcomeRevokedRefused:
		// Never resurrect a credential the operator revoked. Failing the
		// one-shot makes the state visible instead of silently re-enabling the
		// old grant.
		return fmt.Errorf(
			"memory-service token for org %s is revoked; refusing to reactivate it; "+
				"delete the row or issue a new token before starting the profile",
			orgID,
		)
	default:
		return fmt.Errorf("write memory service token: unrecognised outcome %q", outcome)
	}
}

// reconcileAuthCredentials writes the SHA-256 digest of each per-org
// AuthService credential for orgID. Only the digests reach the database; the
// values are never logged or printed. A rotation replaces the stored digest,
// so the previous value stops validating immediately.
func reconcileAuthCredentials(ctx context.Context, tx *sql.Tx, orgID uuid.UUID, cfg bootstrapConfig) error {
	credentials := []serviceCredentialSpec{
		{purpose: token.ServiceCredentialPurposeLifecycle, value: cfg.AuthLifecycleToken, label: "lifecycle"},
		{purpose: token.ServiceCredentialPurposeIssue, value: cfg.AuthIssueToken, label: "issue"},
	}
	for _, credential := range credentials {
		if err := writeServiceCredential(ctx, tx, orgID, credential); err != nil {
			return err
		}
	}
	return nil
}

type serviceCredentialSpec struct {
	purpose string
	value   string
	label   string
}

// writeServiceCredential upserts one per-org AuthService credential digest and
// maps the definer outcome to an operator-facing error without echoing the
// value.
func writeServiceCredential(ctx context.Context, tx *sql.Tx, orgID uuid.UUID, spec serviceCredentialSpec) error {
	digest := stdcrypto.Sum256([]byte(spec.value))
	var outcome string
	var credentialID sql.NullString
	if err := tx.QueryRowContext(ctx, upsertServiceCredentialSQL,
		orgID.String(), spec.purpose, digest[:],
	).Scan(&outcome, &credentialID); err != nil {
		return fmt.Errorf("write %s service credential: %w", spec.label, err)
	}
	switch outcome {
	case credentialOutcomeInserted, credentialOutcomeUnchanged, credentialOutcomeRotated:
		return nil
	case credentialOutcomeHashConflict:
		return fmt.Errorf(
			"%s auth service credential is already bound to another organization or purpose; "+
				"use a distinct value",
			spec.label,
		)
	case credentialOutcomeRevokedRefused:
		return fmt.Errorf(
			"%s auth service credential for org %s is revoked; issue a new value to rotate it",
			spec.label, orgID,
		)
	case credentialOutcomeOrgMissing:
		return fmt.Errorf(
			"%s auth service credential: organization %s is missing or soft-deleted",
			spec.label, orgID,
		)
	default:
		return fmt.Errorf("write %s service credential: unrecognised outcome %q", spec.label, outcome)
	}
}

// insertOrganization upserts by slug so two concurrent bootstraps cannot create
// a second organization. On the created branch the same definer writes the
// allow-all model policy and epoch 1: the policy is part of the creation, so a
// caller that names an existing slug receives created = false and no policy row,
// and a policy failure fails this call and rolls the transaction back. It
// reports the existing ID without touching a token when the slug is already
// present, and names a soft-deleted winner instead of surfacing a bare no-rows
// error.
func insertOrganization(
	ctx context.Context,
	tx *sql.Tx,
	in orgInput,
) (bootstrapResult, error) {
	var created bool
	var orgID uuid.UUID
	var deletedAt sql.NullTime
	if err := tx.QueryRowContext(ctx, upsertOrganizationSQL,
		in.id.String(), in.cfg.OrgName, in.cfg.OrgSlug,
	).Scan(&created, &orgID, &deletedAt); err != nil {
		return bootstrapResult{}, fmt.Errorf("insert organization: %w", err)
	}
	if created {
		return bootstrapResult{}, nil
	}
	if deletedAt.Valid {
		return bootstrapResult{}, fmt.Errorf(
			"organization slug %q belongs to a soft-deleted organization (%s); "+
				"hard-delete it or choose another IBEX_BOOTSTRAP_ORG_SLUG",
			in.cfg.OrgSlug, orgID,
		)
	}
	return bootstrapResult{AlreadyBootstrapped: true, OrgID: orgID}, nil
}

// insertIdentity creates the owner user and the default agent in one definer
// call, so the agent's created_by is the user created alongside it.
func insertIdentity(
	ctx context.Context,
	tx *sql.Tx,
	in identityInput,
) (uuid.UUID, uuid.UUID, error) {
	userID := uuid.New()
	agentID := uuid.New()
	if err := tx.QueryRowContext(ctx, createIdentitySQL,
		in.orgID.String(), userID.String(), in.cfg.UserEmail, in.cfg.UserName,
		agentID.String(), in.cfg.AgentName, in.cfg.AgentSlug,
	).Scan(&userID, &agentID); err != nil {
		return uuid.Nil, uuid.Nil, fmt.Errorf("insert owner user and default agent: %w", err)
	}
	return userID, agentID, nil
}

// insertToken writes the bootstrap PAT and returns its one-time wire value.
func insertToken(
	ctx context.Context,
	tx *sql.Tx,
	in tokenInput,
) (string, error) {
	plaintext, prefix, rowID, err := token.GeneratePAT()
	if err != nil {
		return "", fmt.Errorf("generate bootstrap PAT: %w", err)
	}
	hash, err := crypto.HashToken(plaintext, crypto.ProductionParams())
	if err != nil {
		return "", fmt.Errorf("hash bootstrap PAT: %w", err)
	}
	// The definer echoes the id Go generated; nothing reads it.
	if _, err := tx.ExecContext(ctx, insertPATSQL,
		rowID.String(), in.orgID.String(), in.userID.String(), in.agentID.String(),
		hash, prefix, in.name, bootstrapPermissions(),
	); err != nil {
		return "", fmt.Errorf("insert bootstrap PAT: %w", err)
	}
	return plaintext, nil
}

// printBootstrapResult writes the operator summary and reports a delivery failure.
func printBootstrapResult(w io.Writer, result bootstrapResult) error {
	var b strings.Builder
	if result.AlreadyBootstrapped {
		writeAlreadyBootstrapped(&b, result)
	} else {
		writeBootstrapComplete(&b, result)
	}
	_, err := io.WriteString(w, b.String())
	return err
}

// writeAlreadyBootstrapped writes the idempotent-rerun summary.
func writeAlreadyBootstrapped(b *strings.Builder, result bootstrapResult) {
	writef(b, "already bootstrapped: organization %s exists; no organization or PAT was created\n", result.OrgID)
	if result.MemoryTokenManaged {
		writef(b, "memory service token: service_token row updated from IBEX_MEMORY_API_TOKEN\n")
	}
	if result.AgentMemoryTokensManaged > 0 {
		writef(b, "agent memory tokens: %d per-agent service_token row(s) updated from %s\n",
			result.AgentMemoryTokensManaged, memoryCredentialsEnvVar)
	}
	writeAgentMemorySkippedAndSweep(b, result)
	if result.AuthCredsManaged {
		writef(b, "auth service credentials: per-org lifecycle and issue rows updated\n")
	}
}

// writeAgentMemorySkippedAndSweep reports non-fatal skipped entries and the
// org-scoped sweep counts. It never writes a token, key, or ciphertext.
func writeAgentMemorySkippedAndSweep(b *strings.Builder, result bootstrapResult) {
	if result.AgentMemoryTokensSkipped > 0 {
		writef(b, "agent memory tokens skipped: %d inactive agent entry(ies) from %s\n",
			result.AgentMemoryTokensSkipped, memoryCredentialsEnvVar)
	}
	if result.AgentMemoryCredentialsRevoked > 0 || result.AgentMemoryCredentialsDeleted > 0 {
		writef(b, "agent memory credentials: %d managed token(s) revoked, %d sealed credential(s) deleted\n",
			result.AgentMemoryCredentialsRevoked, result.AgentMemoryCredentialsDeleted)
	}
}

// writeBootstrapComplete writes the first-run summary.
func writeBootstrapComplete(b *strings.Builder, result bootstrapResult) {
	writef(b, "\n")
	writef(b, "%s", bootstrapBanner)
	writef(b, " IBEX BOOTSTRAP COMPLETE\n")
	writef(b, "%s", bootstrapBanner)
	writef(b, " Organization: %s\n", result.OrgID)
	writef(b, " Owner user:   %s\n", result.UserID)
	writef(b, " Agent:        %s\n", result.AgentID)
	if result.MemoryTokenManaged {
		writef(b, " Memory token: service_token row created or updated from IBEX_MEMORY_API_TOKEN\n")
	}
	if result.AgentMemoryTokensManaged > 0 {
		writef(b, " Agent memory tokens: %d per-agent service_token row(s) updated from %s\n",
			result.AgentMemoryTokensManaged, memoryCredentialsEnvVar)
	}
	if result.AgentMemoryTokensSkipped > 0 {
		writef(b, " Agent memory tokens skipped: %d inactive agent entry(ies) from %s\n",
			result.AgentMemoryTokensSkipped, memoryCredentialsEnvVar)
	}
	if result.AgentMemoryCredentialsRevoked > 0 || result.AgentMemoryCredentialsDeleted > 0 {
		writef(b, " Agent memory credentials sweep: %d managed token(s) revoked, %d sealed credential(s) deleted\n",
			result.AgentMemoryCredentialsRevoked, result.AgentMemoryCredentialsDeleted)
	}
	if result.AuthCredsManaged {
		writef(b, " Auth credentials: per-org service credential rows created or updated\n")
	}
	writef(b, "%s", bootstrapRule)
	writePATSection(b, result)
	writef(b, "%s", bootstrapRule)
	writeRecoveryNote(b, result)
	writef(b, "%s", bootstrapBanner)
	writef(b, "\n")
}

// writePATSection writes the PAT file path. The value itself is never printed:
// a container or CI log would retain it.
func writePATSection(b *strings.Builder, result bootstrapResult) {
	if result.PATPath != "" {
		writef(b, " IBEX_BOOTSTRAP_PAT_FILE=%s\n", result.PATPath)
	}
}

// writeRecoveryNote explains how to retrieve the PAT from its file.
func writeRecoveryNote(b *strings.Builder, result bootstrapResult) {
	if result.PATPath != "" {
		writef(b, " Retrieve it with make v1-bootstrap-pat, then delete the file.\n")
	}
	writef(b, " Store it in your secret manager now. Only its Argon2id hash is stored.\n")
}

// writef writes a formatted summary line and discards the builder-only error.
func writef(w io.Writer, format string, args ...any) {
	_, _ = fmt.Fprintf(w, format, args...)
}
