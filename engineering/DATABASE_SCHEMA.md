# IBEX Harness — Database Schema

> **Architecture v2 notice (2026-10-03):** The canonical target architecture, status vocabulary, authority matrix, contract registry, failure semantics, memory lifecycle, evidence model, and implementation gates live in [`engineering/architecture-v2/README.md`](architecture-v2/README.md). This document remains useful for its detailed subject matter, but any conflicting topology, status, SLO, fallback, or production-readiness claim is superseded by architecture-v2 until reconciled through an ADR.

PostgreSQL (OLTP + pgvector), Redis key patterns, and ClickHouse analytics schema. For system architecture and service flows, see [ARCHITECTURE.md](ARCHITECTURE.md).

**Roadmap note:** Phases **0–2.5** schema (orgs, users, agents, tokens, directives, sessions, `llm_traces`, temporal validity, multi-label readiness, relationship graph) is applied. Phase **3** memory schema v2 with **HNSW** (expand migration `000017`), write-path uniqueness (`000018`), conflict escalations (`000019`), and **write-path `memory_labels` population** (3.C.4 / ADR-0048) are shipped. Phase **5** uses graph edges at query time (recursive CTEs) and hybrid retrieval — it does not require a separate graph database by default. See [`engineering/roadmap-archive/legacy-roadmap/`](roadmap-archive/legacy-roadmap/).

**Documentation gate (P2-11).** `python3 infra/scripts/check-schema-doc.py` (wired into `make repo-guards`) compares the table names in this file against `infra/migrations/postgres/*.up.sql` in both directions and fails when they disagree. Two conventions make that possible:

- An **applied** table is recorded either as a `CREATE TABLE` inside a `sql` fence in the PostgreSQL region of this file, or as a per-table heading of the form ``#### `ibex_core.example` (migration `000000`)``.
- A table that is **sketched here but not created by any migration** carries the marker `schema-doc: not-migrated` in the comment block directly above its `CREATE TABLE`, with the reason. Such a table is a planning sketch and the gate does not require a migration for it.

Never delete a marker to make the gate pass; either add the table in a migration or leave the sketch marked.

## Schema Design Philosophy

### Core Principles

1. **Multi-tenancy at the schema level**: Every table that contains customer data has org_id as the first indexed column. Row-Level Security policies enforce this at the database engine level — not just at the application level.

2. **Immutability where it matters**: Billing events, audit logs, and memory versions are append-only. They are never updated or deleted (except via explicit GDPR deletion flows with full audit trails).

3. **Soft deletes with hard deletes for compliance**: Most entities use soft deletes (status column) for operational safety. GDPR deletion requests trigger hard deletes with cryptographically signed deletion certificates.

4. **Schema evolution without downtime**: Every migration follows the expand-contract pattern:
   - Phase 1: Add new columns/tables (backward compatible)
   - Phase 2: Migrate data, update application
   - Phase 3: Remove old columns/tables (cleanup)

5. **Indexes designed for actual query patterns**: Every index exists because a specific query pattern requires it. No speculative indexes.

6. **Constraints at the database level**: Not just in application code. Check constraints, foreign keys, and unique constraints enforced by PostgreSQL regardless of application bugs.

---

### PostgreSQL Schema

#### Schema Organization

```sql
-- Schemas separate concerns and permission domains
CREATE SCHEMA ibex_core;      -- Core platform data
CREATE SCHEMA ibex_billing;   -- Billing and usage
CREATE SCHEMA ibex_audit;     -- Audit logs (append-only)
CREATE SCHEMA ibex_analytics; -- Summary analytics
```

---

#### Organizations and Users

> **Milestone 1.1.1:** `ibex_core.organizations` and `ibex_core.tokens` are applied via numbered SQL in [`infra/migrations/postgres/`](../infra/migrations/postgres/). Run `make db-migrate` after local Compose is up.
>
> **Milestone 1.1.7:** `ibex_core.users` and `ibex_core.agents` are applied as the Phase-1 column subset (see migrations `000006`–`000007`). `tokens.revoked_by` remains a single-column FK (`000008`). `tokens.user_id` / `tokens.agent_id` enforce tenant ownership via composite FKs `(user_id, org_id)` / `(agent_id, org_id)` (`000012`; `users` and `agents` expose `UNIQUE (id, org_id)`). Full-schema columns deferred to Phase 3+ remain documented below but are not yet migrated.
>
> **Milestone 2.3.1:** `ibex_core.directives` and `ibex_core.directive_versions` are applied as the Phase-2 agent-scoped subset (`000009`; see [ADR-0030](../engineering/adr/0030-directive-versioning.md)). The marketplace-oriented columns documented in the DIRECTIVES sections below are not yet migrated.
>
> **Milestone 3.5.A.2:** `ibex_core.failed_tasks` stores exhausted-retry Celery task failures (`000021`; see [ADR-0062](../engineering/adr/0062-worker-task-observability-dead-letter.md)). **No RLS** — operator forensics table (audit-log pattern); worker inserts via service-account GUC.

```sql
-- ================================================================
-- ORGANIZATIONS
-- Root entity for multi-tenancy
-- ================================================================
CREATE TABLE ibex_core.organizations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    slug            TEXT NOT NULL UNIQUE,  -- URL-safe identifier
    tier            TEXT NOT NULL DEFAULT 'free'
                    CHECK (tier IN ('free', 'pro', 'enterprise')),
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'suspended',
                                      'cancelled', 'trial')),

    -- Quotas (overrides default tier limits)
    custom_token_quota_monthly    BIGINT,
    custom_memory_quota           BIGINT,
    custom_agent_quota            INTEGER,

    -- Billing
    stripe_customer_id            TEXT UNIQUE,
    billing_email                 TEXT,
    billing_cycle_anchor          DATE,

    -- Configuration
    settings                      JSONB NOT NULL DEFAULT '{}',
    -- settings schema:
    -- {
    --   "mfa_required": bool,
    --   "ip_allowlist": ["1.2.3.4/24"],
    --   "sso_domain": "company.com",
    --   "data_retention_days": 90,
    --   "memory_extraction_enabled": true,
    --   "drift_detection_enabled": true,
    --   "federation_enabled": false
    -- }

    -- Embedding geometry (ADR-0046 / migration 000013; deployment profile, not per-request)
    embedding_profile             TEXT NOT NULL DEFAULT 'cpu'
                                  CHECK (embedding_profile IN ('cpu', 'gpu', 'hosted')),
    embedding_dim                 INTEGER NOT NULL DEFAULT 384
                                  CHECK (embedding_dim > 0),
    embedding_model_id            TEXT NOT NULL DEFAULT 'all-MiniLM-L6-v2'
                                  CHECK (length(trim(embedding_model_id)) > 0),

    -- Metadata
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at      TIMESTAMPTZ,  -- Soft delete

    CONSTRAINT organizations_slug_format
        CHECK (slug ~ '^[a-z0-9-]+$')
);

-- Indexes
CREATE INDEX idx_organizations_slug
    ON ibex_core.organizations(slug)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_organizations_stripe
    ON ibex_core.organizations(stripe_customer_id)
    WHERE stripe_customer_id IS NOT NULL;

-- RLS
ALTER TABLE ibex_core.organizations ENABLE ROW LEVEL SECURITY;

CREATE POLICY organizations_isolation ON ibex_core.organizations
    USING (
        id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- Trigger: auto-update updated_at
CREATE TRIGGER organizations_updated_at
    BEFORE UPDATE ON ibex_core.organizations
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

-- ================================================================
-- USERS
-- Human users who manage agents via dashboard/API
-- ================================================================
CREATE TABLE ibex_core.users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    email           TEXT NOT NULL,
    name            TEXT NOT NULL,
    avatar_url      TEXT,

    -- Role within organization
    role            TEXT NOT NULL DEFAULT 'member'
                    CHECK (role IN ('owner', 'admin',
                                    'member', 'viewer')),
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'invited',
                                      'suspended', 'deactivated')),

    -- Authentication
    password_hash   TEXT,           -- NULL if SSO-only
    mfa_secret      TEXT,           -- TOTP secret (encrypted)
    mfa_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    mfa_backup_codes TEXT[],        -- Hashed backup codes

    -- SSO
    sso_provider    TEXT,           -- 'keycloak', 'okta', etc.
    sso_subject     TEXT,           -- External identity ID

    -- Session management
    last_login_at   TIMESTAMPTZ,
    last_login_ip   INET,
    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TIMESTAMPTZ,

    -- Preferences
    preferences     JSONB NOT NULL DEFAULT '{}',
    -- preferences schema:
    -- {
    --   "theme": "dark",
    --   "timezone": "UTC",
    --   "notifications": {"email": true, "slack": false}
    -- }

    -- Metadata
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at      TIMESTAMPTZ,

    UNIQUE(org_id, email),
    -- Applied in migration 000012 (composite token subject FKs):
    UNIQUE (id, org_id),  -- users_id_org_unique; required for tokens (user_id, org_id)
    CONSTRAINT users_email_format
        CHECK (email ~ '^[^@]+@[^@]+\.[^@]+$')
);

-- Indexes
CREATE INDEX idx_users_org_id
    ON ibex_core.users(org_id)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_users_email
    ON ibex_core.users(email)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_users_sso
    ON ibex_core.users(sso_provider, sso_subject)
    WHERE sso_provider IS NOT NULL;

-- RLS
ALTER TABLE ibex_core.users ENABLE ROW LEVEL SECURITY;

CREATE POLICY users_isolation ON ibex_core.users
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR id = current_setting('app.current_user_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );
```

---

#### Agents and Directives

```sql
-- ================================================================
-- AGENTS
-- AI agents that use IBEX Harness for memory and context
-- ================================================================
CREATE TABLE ibex_core.agents (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id                  UUID NOT NULL
                            REFERENCES ibex_core.organizations(id)
                            ON DELETE RESTRICT,
    created_by              UUID
                            REFERENCES ibex_core.users(id)
                            ON DELETE SET NULL,

    -- Identity
    name                    TEXT NOT NULL,
    description             TEXT,
    slug                    TEXT NOT NULL,

    -- Current directive
    active_directive_version_id UUID,
    -- FK added after directive_versions table created

    -- Configuration
    config                  JSONB NOT NULL DEFAULT '{}',
    -- config schema:
    -- {
    --   "memory_extraction_enabled": true,
    --   "drift_detection_enabled": true,
    --   "drift_sensitivity": 2.0,
    --   "context_budget_tokens": 4000,
    --   "max_memories_per_context": 20,
    --   "memory_scope": "agent",  -- or "org", "session"
    --   "llm_providers": ["openai", "anthropic"],
    --   "loop_detection_threshold": 5,
    --   "heartbeat_interval_seconds": 10
    -- }

    -- Status
    status                  TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'paused',
                                              'suspended', 'archived')),

    -- Statistics (denormalized for performance)
    total_sessions          INTEGER NOT NULL DEFAULT 0,
    total_memories          INTEGER NOT NULL DEFAULT 0,
    total_tokens_used       BIGINT NOT NULL DEFAULT 0,
    last_active_at          TIMESTAMPTZ,

    -- Metadata
    tags                    TEXT[] NOT NULL DEFAULT '{}',
    metadata                JSONB NOT NULL DEFAULT '{}',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at              TIMESTAMPTZ,

    UNIQUE(org_id, slug),
    -- Applied in migration 000009 (directive/session composite FKs; tokens reuse in 000012):
    UNIQUE (id, org_id),  -- agents_id_org_unique; required for tokens (agent_id, org_id)
    CONSTRAINT agents_slug_format
        CHECK (slug ~ '^[a-z0-9-]+$')
);

-- Indexes
CREATE INDEX idx_agents_org_id
    ON ibex_core.agents(org_id)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_agents_status
    ON ibex_core.agents(org_id, status)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_agents_tags
    ON ibex_core.agents USING gin(tags)
    WHERE deleted_at IS NULL;

-- RLS
ALTER TABLE ibex_core.agents ENABLE ROW LEVEL SECURITY;

CREATE POLICY agents_isolation ON ibex_core.agents
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- ================================================================
-- DIRECTIVES
-- Named containers for directive versions (like a Git repository)
-- ================================================================
CREATE TABLE ibex_core.directives (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    created_by      UUID
                    REFERENCES ibex_core.users(id)
                    ON DELETE SET NULL,

    -- Identity
    name            TEXT NOT NULL,
    description     TEXT,

    -- Marketplace
    is_published    BOOLEAN NOT NULL DEFAULT FALSE,
    marketplace_id  TEXT UNIQUE,  -- External marketplace identifier

    -- Statistics
    total_versions  INTEGER NOT NULL DEFAULT 0,
    total_installs  INTEGER NOT NULL DEFAULT 0,

    -- Metadata
    tags            TEXT[] NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at      TIMESTAMPTZ,

    UNIQUE(org_id, name)
);

-- Indexes
CREATE INDEX idx_directives_org_id
    ON ibex_core.directives(org_id)
    WHERE deleted_at IS NULL;

CREATE INDEX idx_directives_marketplace
    ON ibex_core.directives(is_published)
    WHERE is_published = TRUE AND deleted_at IS NULL;

-- RLS
ALTER TABLE ibex_core.directives ENABLE ROW LEVEL SECURITY;

CREATE POLICY directives_isolation ON ibex_core.directives
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR (is_published = TRUE)
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- ================================================================
-- DIRECTIVE VERSIONS
-- Immutable content of each directive version (Git commits)
-- ================================================================
CREATE TABLE ibex_core.directive_versions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    directive_id        UUID NOT NULL
                        REFERENCES ibex_core.directives(id)
                        ON DELETE RESTRICT,
    org_id              UUID NOT NULL
                        REFERENCES ibex_core.organizations(id)
                        ON DELETE RESTRICT,
    created_by          UUID
                        REFERENCES ibex_core.users(id)
                        ON DELETE SET NULL,

    -- Version information
    version_number      INTEGER NOT NULL,
    parent_version_id   UUID
                        REFERENCES ibex_core.directive_versions(id)
                        ON DELETE RESTRICT,

    -- Content (immutable after creation)
    content             TEXT NOT NULL,
    content_hash        TEXT NOT NULL,  -- SHA-256 for integrity
    content_tokens      INTEGER NOT NULL, -- Pre-computed token count

    -- Status lifecycle: draft → review → active → deprecated/revoked
    status              TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'review',
                                          'active', 'deprecated',
                                          'revoked')),

    -- Review and approval
    review_requested_at TIMESTAMPTZ,
    review_approved_at  TIMESTAMPTZ,
    review_approved_by  UUID REFERENCES ibex_core.users(id),
    review_notes        TEXT,

    -- Regression testing
    regression_test_status TEXT
                        CHECK (regression_test_status IN (
                            'pending', 'running', 'passed',
                            'failed', 'skipped'
                        )),
    regression_test_results JSONB,
    -- {
    --   "total_scenarios": 50,
    --   "passed": 48,
    --   "failed": 2,
    --   "failure_details": [...]
    -- }

    -- Promotion
    activated_at        TIMESTAMPTZ,
    activated_by        UUID REFERENCES ibex_core.users(id),
    deprecated_at       TIMESTAMPTZ,
    revoked_at          TIMESTAMPTZ,
    revoked_by          UUID REFERENCES ibex_core.users(id),
    revoke_reason       TEXT,

    -- Change notes
    change_summary      TEXT,
    breaking_changes    BOOLEAN NOT NULL DEFAULT FALSE,

    -- Metadata
    metadata            JSONB NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(directive_id, version_number),
    -- Only one active version per directive
    UNIQUE NULLS NOT DISTINCT (directive_id, status)
        WHERE status = 'active'
);

-- Indexes
CREATE INDEX idx_directive_versions_directive_id
    ON ibex_core.directive_versions(directive_id);

CREATE INDEX idx_directive_versions_status
    ON ibex_core.directive_versions(directive_id, status);

CREATE INDEX idx_directive_versions_org_active
    ON ibex_core.directive_versions(org_id)
    WHERE status = 'active';

-- RLS
ALTER TABLE ibex_core.directive_versions ENABLE ROW LEVEL SECURITY;

CREATE POLICY directive_versions_isolation
    ON ibex_core.directive_versions
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- Add FK from agents to directive_versions
ALTER TABLE ibex_core.agents
    ADD CONSTRAINT agents_active_directive_version_fk
    FOREIGN KEY (active_directive_version_id)
    REFERENCES ibex_core.directive_versions(id)
    ON DELETE RESTRICT;

-- ================================================================
-- DIRECTIVE SCENARIOS
-- Behavioral test scenarios for regression testing
-- schema-doc: not-migrated — planning sketch; no migration creates this table.
-- The applied directive tables are directives and directive_versions (000009).
-- ================================================================
CREATE TABLE ibex_core.directive_scenarios (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    directive_id    UUID NOT NULL
                    REFERENCES ibex_core.directives(id)
                    ON DELETE CASCADE,
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    created_by      UUID
                    REFERENCES ibex_core.users(id)
                    ON DELETE SET NULL,

    -- Scenario definition
    name            TEXT NOT NULL,
    description     TEXT,
    input_messages  JSONB NOT NULL,
    -- [{"role": "user", "content": "..."}]
    expected_behavior TEXT NOT NULL,
    -- Natural language description of expected behavior
    -- Used by LLM judge for evaluation

    -- Classification
    category        TEXT,  -- e.g., "safety", "capability", "format"
    is_critical     BOOLEAN NOT NULL DEFAULT FALSE,
    -- Critical scenarios: failure blocks promotion

    -- Metadata
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at      TIMESTAMPTZ
);

-- Indexes
CREATE INDEX idx_directive_scenarios_directive_id
    ON ibex_core.directive_scenarios(directive_id)
    WHERE deleted_at IS NULL;
```

---

#### Memory System

> **Shipped (2.5.G5.M1 / ADR-0047):** foundation `ibex_core.memories` via
> `000014_create_memories_temporal` — tenancy, content, scalar category/status,
> and bi-temporal columns (`valid_from` / `valid_until` / `observed_at`).
> **Shipped (2.5.G5.M2 / ADR-0048):** `ibex_core.memory_labels` multi-label join
> table with per-label confidence; `memories.category` synced as primary when
> labels exist. **Write-path population** (3.C.4): optional `labels[]` on
> `POST /v1/memories`; transactional insert in memory service orchestrator.
> **Shipped (2.5.G5.M3 / ADR-0049):** `ibex_core.memory_relationships` typed
> edges with dual composite FKs, FORCE RLS, bidirectional traversal indexes,
> `memory_supersession_edges` view, and `resolve_supersession_tip`.
> **Shipped (5.B.1/5.B.2 / ADR-0094):** `resolve_supersession_tip` is now consumed by a
> bounded both-direction traversal (`GET /v1/memories/{id}/lineage`, depth ≤ 5, edge cap
> 100), and the read path resolves pending conflict escalations per hydrated row through
> two partial indexes on `memory_conflict_escalations` — `(org_id, new_memory_id)` and
> `(org_id, candidate_memory_id)`, both `WHERE status = 'pending'` (migrations
> `000057`/`000058`) — so an unresolved conflict can be suppressed without a second query.
> **Shipped (3.1.1 / ADR-0052):** expand `memories` with `embedding vector(1024)`,
> `embedding_model` / `embedding_dim`, quality columns, generated `search_vector`,
> HNSW + validity + GIN indexes (`000017_memory_schema_v2_expand`). Physical rename
> `category` → `primary_category` deferred.

```sql
-- ================================================================
-- MEMORIES (foundation — migration 000014 / ADR-0047)
-- Temporal validity included; embedding columns deferred to 3.1.1
-- ================================================================
CREATE TABLE ibex_core.memories (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    agent_id        UUID NOT NULL,
    session_id      UUID,
    created_by_user UUID
                    REFERENCES ibex_core.users(id)
                    ON DELETE SET NULL,

    -- Content
    content         TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    -- SHA-256 of normalized content (exact dedup; app-enforced format)
    content_tokens  INTEGER NOT NULL,
    -- Pre-computed for budget management

    -- Classification (scalar primary; multi-label in memory_labels / ADR-0048.
    -- When labels exist, category is synced to highest-confidence label.)
    category        TEXT NOT NULL DEFAULT 'factual'
                    CHECK (category IN (
                        'factual',
                        'preference',
                        'behavioral',
                        'episodic',
                        'procedural'
                    )),

    -- Lifecycle
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN (
                        'active',
                        'superseded',
                        'merged_into',
                        'archived',
                        'quarantined',
                        'deleted'
                    )),
    deleted_at      TIMESTAMPTZ,

    -- Temporal validity (half-open [valid_from, valid_until);
    -- NULL valid_until = still open). observed_at = when IBEX learned the fact.
    valid_from      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_until     TIMESTAMPTZ,
    observed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (id, org_id),
    CONSTRAINT memories_agent_org_fk
        FOREIGN KEY (agent_id, org_id)
        REFERENCES ibex_core.agents (id, org_id)
        ON DELETE CASCADE,
    CONSTRAINT memories_session_org_fk
        FOREIGN KEY (session_id, org_id)
        REFERENCES ibex_core.sessions (id, org_id),
    CONSTRAINT memories_content_not_empty CHECK (length(content) > 0),
    CONSTRAINT memories_content_max CHECK (octet_length(content) <= 10000),
    CONSTRAINT memories_content_hash_not_empty CHECK (length(content_hash) > 0),
    CONSTRAINT memories_content_tokens_nonneg CHECK (content_tokens >= 0),
    CONSTRAINT memories_valid_interval_chk
        CHECK (valid_until IS NULL OR valid_until > valid_from)
);

-- Operational indexes (temporal GiST / range indexes deferred until query patterns exist)
CREATE INDEX idx_memories_agent_active
    ON ibex_core.memories(org_id, agent_id)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE INDEX idx_memories_content_hash
    ON ibex_core.memories(org_id, agent_id, content_hash);

-- Exact dedup (m3.C.2 / ADR-0055): one live active row per hash per agent.
CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS idx_memories_org_agent_content_hash_active
    ON ibex_core.memories (org_id, agent_id, content_hash)
    WHERE status = 'active' AND deleted_at IS NULL;

CREATE INDEX idx_memories_session_id
    ON ibex_core.memories(org_id, session_id)
    WHERE session_id IS NOT NULL;

ALTER TABLE ibex_core.memories ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.memories FORCE ROW LEVEL SECURITY;

CREATE POLICY memories_isolation ON ibex_core.memories
    USING (ibex_core.rls_org_visible(org_id));

-- ================================================================
-- MEMORY LABELS (migration 000015 / ADR-0048)
-- Multi-label taxonomy; category on memories is primary when labels exist
-- ================================================================
CREATE TABLE ibex_core.memory_labels (
    memory_id   UUID NOT NULL,
    org_id      UUID NOT NULL
                REFERENCES ibex_core.organizations(id)
                ON DELETE RESTRICT,
    label       TEXT NOT NULL
                CHECK (label IN (
                    'factual',
                    'preference',
                    'behavioral',
                    'episodic',
                    'procedural'
                )),
    confidence  NUMERIC(3,2) NOT NULL DEFAULT 1.00
                CHECK (confidence >= 0 AND confidence <= 1),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (memory_id, label),
    CONSTRAINT memory_labels_memory_org_fk
        FOREIGN KEY (memory_id, org_id)
        REFERENCES ibex_core.memories (id, org_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_memory_labels_org_label
    ON ibex_core.memory_labels (org_id, label);

ALTER TABLE ibex_core.memory_labels ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.memory_labels FORCE ROW LEVEL SECURITY;

CREATE POLICY memory_labels_isolation ON ibex_core.memory_labels
    USING (ibex_core.rls_org_visible(org_id));

-- Trigger sync_memory_primary_category: WHEN labels remain, set
-- memories.category = ORDER BY confidence DESC, label ASC LIMIT 1.
-- When zero labels remain, leave category unchanged.
-- (Logical name = primary category; physical rename deferred — ADR-0052.)

-- ================================================================
-- MEMORIES EXPAND (migration 000017 / ADR-0052) — additive only
-- Do not greenfield-CREATE memories, memory_labels, or memory_relationships.
-- ================================================================
-- Columns added on ibex_core.memories:
--   embedding vector(1024) NULL,
--   embedding_model TEXT NULL
--     CHECK NULL or char_length <= 256 (memories_embedding_model_len_chk),
--   embedding_dim INTEGER NULL,
--   CHECK memories_embedding_triplet_chk (all NULL or embedding+model+dim=1024),
--   confidence NUMERIC(3,2) NOT NULL DEFAULT 0.80,
--   usefulness_score NUMERIC(3,2) NOT NULL DEFAULT 0.50,
--   source TEXT NOT NULL DEFAULT 'extracted'
--     CHECK IN ('extracted','user_provided','imported','inferred'),
--   superseded_by UUID, merged_into UUID
--     (composite FKs to memories(id, org_id)),
--   retrieval_count INTEGER NOT NULL DEFAULT 0,
--   last_retrieved_at TIMESTAMPTZ,
--   pii_detected / pii_redacted BOOLEAN NOT NULL DEFAULT FALSE,
--   metadata JSONB NOT NULL DEFAULT '{}'
--     CHECK jsonb_typeof = 'object' AND octet_length(text) <= 8192,
--   search_vector tsvector GENERATED ALWAYS AS
--     (setweight(to_tsvector('english', coalesce(content,'')), 'A')) STORED
--
-- Indexes:
--   idx_memories_embedding_hnsw USING hnsw (embedding vector_cosine_ops)
--     WITH (m = 16, ef_construction = 64)
--     WHERE status = 'active' AND deleted_at IS NULL
--   idx_memories_validity (org_id, agent_id, valid_from, valid_until)
--     WHERE status = 'active' AND deleted_at IS NULL
--   idx_memories_search_vector USING GIN (search_vector)
--     WHERE status = 'active' AND deleted_at IS NULL

-- ================================================================
-- MEMORY / SESSION LIFECYCLE FENCE (migration 000045, GAP-007 provisional)
-- Additive columns; the trigger pair below owns them, callers cannot forge them.
--   ibex_core.memories: lifecycle_revision BIGINT NOT NULL DEFAULT 1,
--                       tombstoned BOOLEAN NOT NULL DEFAULT FALSE,
--                       expires_at TIMESTAMPTZ
--   ibex_core.sessions: lifecycle_revision BIGINT NOT NULL DEFAULT 1
-- tombstoned is terminal (a tombstone cannot be cleared) and wins in every
-- retrieval mode; bump_memory_lifecycle_revision() /
-- bump_session_lifecycle_revision() advance the revision only when lifecycle
-- state actually changes, so index, score, and feedback writes cannot forge it.
-- Lifecycle events leave through ibex_core.memory_lifecycle_outbox below.

-- ================================================================
-- MEMORY RELATIONSHIPS (migration 000016 / ADR-0049)
-- Typed edges; supersedes means source replaces target
-- ================================================================
CREATE TABLE ibex_core.memory_relationships (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id              UUID NOT NULL
                        REFERENCES ibex_core.organizations(id)
                        ON DELETE RESTRICT,
    source_memory_id    UUID NOT NULL,
    target_memory_id    UUID NOT NULL,
    relationship_type   TEXT NOT NULL
                        CHECK (relationship_type IN (
                            'supersedes',    -- source replaces target
                            'contradicts',   -- source contradicts target
                            'specializes',   -- source is more specific
                            'generalizes',   -- source is more general
                            'merged_from',   -- source merged from target
                            'derived_from'   -- source derived from target
                        )),
    confidence          NUMERIC(3,2) NOT NULL DEFAULT 0.90
                        CHECK (confidence >= 0 AND confidence <= 1),
    resolution_notes    TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (source_memory_id, target_memory_id, relationship_type),
    CONSTRAINT memory_relationships_no_self_loop_chk
        CHECK (source_memory_id <> target_memory_id),
    CONSTRAINT memory_relationships_source_org_fk
        FOREIGN KEY (source_memory_id, org_id)
        REFERENCES ibex_core.memories (id, org_id)
        ON DELETE CASCADE,
    CONSTRAINT memory_relationships_target_org_fk
        FOREIGN KEY (target_memory_id, org_id)
        REFERENCES ibex_core.memories (id, org_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_memory_relationships_org_source_type
    ON ibex_core.memory_relationships (org_id, source_memory_id, relationship_type);
CREATE INDEX idx_memory_relationships_org_target_type
    ON ibex_core.memory_relationships (org_id, target_memory_id, relationship_type);

ALTER TABLE ibex_core.memory_relationships ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.memory_relationships FORCE ROW LEVEL SECURITY;

CREATE POLICY memory_relationships_isolation ON ibex_core.memory_relationships
    USING (ibex_core.rls_org_visible(org_id));

-- View memory_supersession_edges: supersedes-only projection (security_invoker).
-- Function resolve_supersession_tip(org_id, memory_id, max_depth DEFAULT 5):
-- walk incoming supersedes to current tip with depth + cycle guards.

-- ================================================================
-- MEMORY VERSIONS
-- Append-only history of memory changes
-- (Never updated, only new rows inserted)
-- schema-doc: not-migrated — planning sketch; no migration creates this table.
-- Memory history is carried by evidence tables, memory_lifecycle_outbox and the
-- append-only memory_revision_ledger (000101).
-- ================================================================
CREATE TABLE ibex_core.memory_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    memory_id       UUID NOT NULL
                    REFERENCES ibex_core.memories(id)
                    ON DELETE CASCADE,
    org_id          UUID NOT NULL,
    version_number  INTEGER NOT NULL,
    operation       TEXT NOT NULL
                    CHECK (operation IN (
                        'created', 'updated', 'status_changed',
                        'confidence_updated', 'merged', 'deleted'
                    )),
    previous_content    TEXT,
    new_content         TEXT,
    previous_status     TEXT,
    new_status          TEXT,
    change_reason       TEXT,
    changed_by          UUID REFERENCES ibex_core.users(id),
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(memory_id, version_number)
)
PARTITION BY RANGE (changed_at);

-- Monthly partitions
-- schema-doc: not-migrated — planning sketch partition of the unapplied memory_versions.
CREATE TABLE ibex_core.memory_versions_2024_01
    PARTITION OF ibex_core.memory_versions
    FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');
-- Additional partitions created monthly by migration scripts

CREATE INDEX idx_memory_versions_memory_id
    ON ibex_core.memory_versions(memory_id);
```

---

#### Session Management

> **Milestone 2.4.1:** `ibex_core.sessions` and `ibex_core.checkpoints` are applied as the Phase-2 subset (`000010`; see [ADR-0032](../engineering/adr/0032-session-data-model.md)): hashes/metadata, soft delete, append-only checkpoints, FORCE RLS. Heartbeat, loop detection, and other fuller columns documented below are not yet migrated.

```sql
-- ================================================================
-- SESSIONS
-- Tracks agent execution sessions with full lifecycle
-- ================================================================
CREATE TABLE ibex_core.sessions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Using UUID v7 (time-ordered) for:
    -- 1. Chronological sorting by ID
    -- 2. Better index performance than random UUID
    -- 3. No need for separate created_at index in most queries

    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    agent_id        UUID NOT NULL
                    REFERENCES ibex_core.agents(id)
                    ON DELETE RESTRICT,
    user_id         UUID
                    REFERENCES ibex_core.users(id)
                    ON DELETE SET NULL,
    directive_version_id UUID
                    REFERENCES ibex_core.directive_versions(id)
                    ON DELETE RESTRICT,

    -- Status state machine:
    -- initializing → active → suspended → resuming → completed
    --                       → failed
    --                       → abandoned (suspended > 30 days)
    status          TEXT NOT NULL DEFAULT 'initializing'
                    CHECK (status IN (
                        'initializing', 'active', 'suspended',
                        'resuming', 'completed', 'failed', 'abandoned'
                    )),

    -- Timing
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_heartbeat_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at        TIMESTAMPTZ,
    suspended_at        TIMESTAMPTZ,

    -- Checkpoint tracking
    checkpoint_sequence INTEGER NOT NULL DEFAULT 0,
    last_checkpoint_at  TIMESTAMPTZ,

    -- Loop detection
    loop_detection_fingerprints JSONB NOT NULL DEFAULT '[]',
    -- Last 20 tool call semantic fingerprints
    loop_suspected      BOOLEAN NOT NULL DEFAULT FALSE,
    loop_suspected_at   TIMESTAMPTZ,

    -- Behavioral tracking
    total_turns         INTEGER NOT NULL DEFAULT 0,
    total_tokens_used   BIGINT NOT NULL DEFAULT 0,
    total_memories_read INTEGER NOT NULL DEFAULT 0,
    total_memories_written INTEGER NOT NULL DEFAULT 0,
    total_tool_calls    INTEGER NOT NULL DEFAULT 0,
    error_count         INTEGER NOT NULL DEFAULT 0,

    -- Recovery information
    recovery_attempts   INTEGER NOT NULL DEFAULT 0,
    last_error          TEXT,
    last_error_at       TIMESTAMPTZ,

    -- Session metadata
    client_sdk_version  TEXT,
    client_language     TEXT,
    environment         TEXT,  -- 'development', 'staging', 'production'
    tags                TEXT[] NOT NULL DEFAULT '{}',
    metadata            JSONB NOT NULL DEFAULT '{}'
);

-- Indexes
CREATE INDEX idx_sessions_agent_id
    ON ibex_core.sessions(org_id, agent_id);

CREATE INDEX idx_sessions_status
    ON ibex_core.sessions(org_id, status)
    WHERE status IN ('active', 'suspended', 'resuming');

CREATE INDEX idx_sessions_heartbeat
    ON ibex_core.sessions(last_heartbeat_at)
    WHERE status = 'active';
-- Used by: heartbeat monitor to find stale sessions

CREATE INDEX idx_sessions_recent
    ON ibex_core.sessions(org_id, agent_id, started_at DESC);

-- RLS
ALTER TABLE ibex_core.sessions ENABLE ROW LEVEL SECURITY;

CREATE POLICY sessions_isolation ON ibex_core.sessions
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- Add FK from memories to sessions
ALTER TABLE ibex_core.memories
    ADD CONSTRAINT memories_session_id_fk
    FOREIGN KEY (session_id)
    REFERENCES ibex_core.sessions(id)
    ON DELETE SET NULL;

-- ================================================================
-- CHECKPOINTS
-- Immutable session state snapshots for crash recovery
-- ================================================================
CREATE TABLE ibex_core.checkpoints (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id          UUID NOT NULL
                        REFERENCES ibex_core.sessions(id)
                        ON DELETE CASCADE,
    org_id              UUID NOT NULL,
    sequence_number     INTEGER NOT NULL,

    -- State (compressed JSONB)
    state               JSONB NOT NULL,
    -- {
    --   "conversation": [...],      -- Message history
    --   "pending_memories": [...],  -- Writes not yet confirmed
    --   "completed_tools": [...],   -- Completed tool calls
    --   "plan_state": {...},        -- Agent plan tree
    --   "context_snapshot": "...",  -- Last assembled context
    --   "variables": {...}          -- Agent variables
    -- }
    state_hash          TEXT NOT NULL,
    -- SHA-256 of state for integrity verification
    state_size_bytes    INTEGER NOT NULL,
    is_compressed       BOOLEAN NOT NULL DEFAULT TRUE,

    -- Validity
    is_valid            BOOLEAN NOT NULL DEFAULT TRUE,
    validation_error    TEXT,

    -- Timing
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(session_id, sequence_number)
);

-- Indexes
CREATE INDEX idx_checkpoints_session_id
    ON ibex_core.checkpoints(session_id, sequence_number DESC)
    WHERE is_valid = TRUE;

-- Partial index: find latest valid checkpoint efficiently
CREATE INDEX idx_checkpoints_latest_valid
    ON ibex_core.checkpoints(session_id, sequence_number DESC)
    WHERE is_valid = TRUE;

-- ================================================================
-- SESSION EVENTS
-- Append-only event log for session replay
-- The applied table is migration 000036; see "Evidence plane" below.
-- ================================================================
CREATE TABLE ibex_core.session_events (
    id              BIGSERIAL,
    -- Use BIGSERIAL for performance (sequential, no UUID overhead)
    session_id      UUID NOT NULL
                    REFERENCES ibex_core.sessions(id)
                    ON DELETE CASCADE,
    org_id          UUID NOT NULL,
    sequence_number INTEGER NOT NULL,

    event_type      TEXT NOT NULL
                    CHECK (event_type IN (
                        'session_started',
                        'session_completed',
                        'session_failed',
                        'session_suspended',
                        'session_resumed',
                        'checkpoint_created',
                        'inference_request',
                        'inference_response',
                        'memory_read',
                        'memory_written',
                        'tool_called',
                        'tool_completed',
                        'tool_failed',
                        'directive_updated',
                        'loop_detected',
                        'error_occurred'
                    )),

    -- Event data
    data            JSONB NOT NULL,
    -- Varies by event_type:
    -- inference_request: {messages, model, context_tokens}
    -- memory_read: {memory_ids, query, scores}
    -- tool_called: {tool_name, args, idempotency_key}

    -- Archival location
    archived_to     TEXT,
    -- S3/MinIO key after archival

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (id),
    UNIQUE(session_id, sequence_number)
)
PARTITION BY RANGE (created_at);

-- Monthly partitions
-- schema-doc: not-migrated — planning sketch; 000036 applies session_events unpartitioned.
CREATE TABLE ibex_core.session_events_2024_01
    PARTITION OF ibex_core.session_events
    FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');

CREATE INDEX idx_session_events_session_id
    ON ibex_core.session_events(session_id, sequence_number);
```

---

#### Authentication and Tokens

```sql
-- ================================================================
-- TOKENS
-- All authentication tokens (PAT, Org, Service, Marketplace)
-- Session tokens are JWTs stored client-side, not in DB
-- ================================================================
CREATE TABLE ibex_core.tokens (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE CASCADE,
    user_id         UUID,
    -- Composite tenant FK (000012): FOREIGN KEY (user_id, org_id)
    -- REFERENCES ibex_core.users (id, org_id) ON DELETE CASCADE
    agent_id        UUID,
    -- Composite tenant FK (000012): FOREIGN KEY (agent_id, org_id)
    -- REFERENCES ibex_core.agents (id, org_id) ON DELETE CASCADE

    -- Token classification
    type            TEXT NOT NULL
                    CHECK (type IN (
                        'pat',          -- Personal Access Token
                        'org_token',    -- Organization-scoped token
                        'service_token',-- Internal service-to-service
                        'marketplace'   -- Third-party publishers
                    )),

    -- Stored hash (never store plaintext)
    hash            TEXT NOT NULL UNIQUE,
    -- Argon2id hash of the actual token value

    -- Token prefix for display (first 8 chars of token, safe to show)
    prefix          TEXT NOT NULL,
    -- Example: "ibex_pat_" prefix shown in UI for identification

    -- Description
    name            TEXT NOT NULL,
    description     TEXT,

    -- Permissions (64-bit bitmap)
    permissions     BIGINT NOT NULL,

    -- Validity
    expires_at      TIMESTAMPTZ,
    -- NULL means non-expiring (PATs)

    -- Revocation
    is_revoked      BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_at      TIMESTAMPTZ,
    revoked_by      UUID REFERENCES ibex_core.users(id),
    revoke_reason   TEXT,

    -- Usage tracking
    last_used_at    TIMESTAMPTZ,
    last_used_ip    INET,
    use_count       BIGINT NOT NULL DEFAULT 0,

    -- IP restriction (enterprise feature)
    allowed_ips     INET[],

    -- Metadata
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX idx_tokens_org_id
    ON ibex_core.tokens(org_id)
    WHERE is_revoked = FALSE;

CREATE INDEX idx_tokens_user_id
    ON ibex_core.tokens(user_id)
    WHERE user_id IS NOT NULL AND is_revoked = FALSE;

CREATE INDEX idx_tokens_hash
    ON ibex_core.tokens(hash);
-- Most critical index: called on every request

-- RLS
ALTER TABLE ibex_core.tokens ENABLE ROW LEVEL SECURITY;

CREATE POLICY tokens_isolation ON ibex_core.tokens
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- ================================================================
-- RATE LIMIT OVERRIDES (m4.B.2)
-- Org- and agent-scoped RPM overrides for the proxy hierarchical limiter.
-- agent_id NULL = org-level row (exactly one via partial unique index).
-- ================================================================
CREATE TABLE ibex_core.rate_limit_overrides (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id               UUID NOT NULL
                         REFERENCES ibex_core.organizations(id)
                         ON DELETE CASCADE,
    agent_id             UUID,
    requests_per_minute  INTEGER NOT NULL
                         CHECK (requests_per_minute >= 1),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT rate_limit_overrides_agent_unique UNIQUE (org_id, agent_id),
    CONSTRAINT rate_limit_overrides_agent_org_fk
        FOREIGN KEY (agent_id, org_id)
        REFERENCES ibex_core.agents (id, org_id)
        ON DELETE CASCADE
);

CREATE UNIQUE INDEX rate_limit_overrides_org_level_uidx
    ON ibex_core.rate_limit_overrides (org_id)
    WHERE agent_id IS NULL;

CREATE INDEX idx_rate_limit_overrides_org_id
    ON ibex_core.rate_limit_overrides (org_id);

ALTER TABLE ibex_core.rate_limit_overrides ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.rate_limit_overrides FORCE ROW LEVEL SECURITY;

CREATE POLICY rate_limit_overrides_isolation ON ibex_core.rate_limit_overrides
    USING (
        (
            NULLIF(current_setting('app.current_org_id', true), '') IS NOT NULL
            AND org_id = current_setting('app.current_org_id', true)::UUID
        )
        OR current_setting('app.is_service_account', true) = 'true'
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON ibex_core.rate_limit_overrides TO ibex_app;

-- ================================================================
-- ORG MODEL POLICIES (m4.C.2 / ADR-0075; fallback_chain m4.C.4 / ADR-0077)
-- Per-org allow/deny globs for model routing; fallback_chain opt-in (max 8 entries)
-- ================================================================
CREATE TABLE ibex_core.org_model_policies (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         UUID NOT NULL
                   REFERENCES ibex_core.organizations(id)
                   ON DELETE CASCADE,
    model_pattern  TEXT NOT NULL
                   CHECK (char_length(model_pattern) BETWEEN 1 AND 256),
    allowed        BOOLEAN NOT NULL,
    priority       INTEGER NOT NULL,
    fallback_chain TEXT[] NOT NULL DEFAULT '{}'
                   CHECK (cardinality(fallback_chain) <= 8),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT org_model_policies_org_pattern_unique UNIQUE (org_id, model_pattern)
);

CREATE INDEX idx_org_model_policies_org_priority
    ON ibex_core.org_model_policies (org_id, priority ASC);

ALTER TABLE ibex_core.org_model_policies ENABLE ROW LEVEL SECURITY;
ALTER TABLE ibex_core.org_model_policies FORCE ROW LEVEL SECURITY;

CREATE POLICY org_model_policies_isolation ON ibex_core.org_model_policies
    USING (
        (
            NULLIF(current_setting('app.current_org_id', true), '') IS NOT NULL
            AND org_id = current_setting('app.current_org_id', true)::UUID
        )
        OR current_setting('app.is_service_account', true) = 'true'
    );

GRANT SELECT, INSERT, UPDATE, DELETE ON ibex_core.org_model_policies TO ibex_app;

-- ================================================================
-- MFA CHALLENGES
-- Temporary MFA verification challenges
-- schema-doc: not-migrated — planning sketch; operator step-up uses
-- user_totp_secrets (000033) plus the operator_action_ledger (000035).
-- ================================================================
CREATE TABLE ibex_core.mfa_challenges (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL
                REFERENCES ibex_core.users(id)
                ON DELETE CASCADE,
    operation   TEXT NOT NULL,
    -- What operation requires MFA verification

    -- Challenge state
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    verified_at TIMESTAMPTZ,
    attempts    INTEGER NOT NULL DEFAULT 0,

    -- Expiry
    expires_at  TIMESTAMPTZ NOT NULL
                DEFAULT NOW() + INTERVAL '5 minutes',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_mfa_challenges_user_id
    ON ibex_core.mfa_challenges(user_id)
    WHERE is_verified = FALSE
    AND expires_at > NOW();
```

---

#### Behavioral Fingerprinting

```sql
-- ================================================================
-- BEHAVIORAL FINGERPRINTS
-- Statistical snapshots of agent behavior
-- schema-doc: not-migrated — planning sketch; no migration creates this table.
-- ================================================================
CREATE TABLE ibex_core.behavioral_fingerprints (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    agent_id        UUID NOT NULL
                    REFERENCES ibex_core.agents(id)
                    ON DELETE CASCADE,

    -- Computation window
    computed_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    window_start        TIMESTAMPTZ NOT NULL,
    window_end          TIMESTAMPTZ NOT NULL,
    trace_count         INTEGER NOT NULL,
    -- How many traces this fingerprint is based on

    -- Token usage features
    avg_prompt_tokens   NUMERIC(10,2) NOT NULL,
    std_prompt_tokens   NUMERIC(10,2) NOT NULL,
    avg_completion_tokens NUMERIC(10,2) NOT NULL,
    std_completion_tokens NUMERIC(10,2) NOT NULL,
    p95_total_tokens    NUMERIC(10,2) NOT NULL,

    -- Response characteristics
    avg_response_length NUMERIC(10,2) NOT NULL,
    avg_sentence_count  NUMERIC(10,2) NOT NULL,
    avg_response_time_ms NUMERIC(10,2) NOT NULL,

    -- Tool usage
    tool_call_rate      NUMERIC(5,4) NOT NULL,
    -- Fraction of calls that include tool usage
    unique_tools_used   INTEGER NOT NULL,
    tool_distribution   JSONB NOT NULL DEFAULT '{}',
    -- {"tool_name": 0.35, "other_tool": 0.65}

    -- Error rates
    error_rate          NUMERIC(5,4) NOT NULL,
    timeout_rate        NUMERIC(5,4) NOT NULL,

    -- Memory access patterns
    avg_memories_retrieved  NUMERIC(5,2) NOT NULL,
    memory_hit_rate         NUMERIC(5,4) NOT NULL,
    -- Fraction of retrievals that return results

    -- Semantic features (embedding centroid of responses)
    response_embedding_centroid vector(384),

    -- Baseline tracking
    is_baseline         BOOLEAN NOT NULL DEFAULT FALSE,
    -- The fingerprint used as the comparison baseline

    -- Computed drift from baseline (null if this IS baseline)
    drift_from_baseline JSONB,
    -- {
    --   "severity": "low|medium|high",
    --   "alerts": [
    --     {
    --       "feature": "tool_call_rate",
    --       "z_score": 3.2,
    --       "baseline_value": 0.4,
    --       "current_value": 0.8
    --     }
    --   ]
    -- }

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX idx_behavioral_fingerprints_agent_id
    ON ibex_core.behavioral_fingerprints(org_id, agent_id,
                                          computed_at DESC);

CREATE INDEX idx_behavioral_fingerprints_baseline
    ON ibex_core.behavioral_fingerprints(agent_id)
    WHERE is_baseline = TRUE;

-- ================================================================
-- DRIFT ALERTS
-- Generated when behavioral drift exceeds thresholds
-- schema-doc: not-migrated — planning sketch; no migration creates this table.
-- ================================================================
CREATE TABLE ibex_core.drift_alerts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE RESTRICT,
    agent_id        UUID NOT NULL
                    REFERENCES ibex_core.agents(id)
                    ON DELETE CASCADE,
    fingerprint_id  UUID NOT NULL
                    REFERENCES ibex_core.behavioral_fingerprints(id)
                    ON DELETE CASCADE,

    severity        TEXT NOT NULL
                    CHECK (severity IN ('low', 'medium', 'high')),

    status          TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN (
                        'open',           -- Not yet reviewed
                        'acknowledged',   -- User has seen it
                        'resolved',       -- User resolved it
                        'false_positive'  -- Marked as not a real issue
                    )),

    -- Alert details
    alerts          JSONB NOT NULL,
    -- Array of individual feature drift alerts

    -- Resolution
    resolved_at     TIMESTAMPTZ,
    resolved_by     UUID REFERENCES ibex_core.users(id),
    resolution_notes TEXT,

    -- Notifications
    notification_sent_at TIMESTAMPTZ,
    notification_channels TEXT[],

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_drift_alerts_agent_id
    ON ibex_core.drift_alerts(org_id, agent_id, created_at DESC);

CREATE INDEX idx_drift_alerts_open
    ON ibex_core.drift_alerts(org_id, status)
    WHERE status = 'open';

-- RLS
ALTER TABLE ibex_core.drift_alerts ENABLE ROW LEVEL SECURITY;
CREATE POLICY drift_alerts_isolation ON ibex_core.drift_alerts
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );
```

---

#### Billing and Usage

```sql
-- ================================================================
-- USAGE COUNTERS
-- Real-time usage tracking (Redis is source, this is persistence)
-- schema-doc: not-migrated — planning sketch; 000038 applies rate cards,
-- budget periods, and enforcement decisions instead of monthly counters.
-- ================================================================
CREATE TABLE ibex_billing.usage_counters (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID NOT NULL
                    REFERENCES ibex_core.organizations(id)
                    ON DELETE CASCADE,

    -- Billing period
    period_year     SMALLINT NOT NULL,
    period_month    SMALLINT NOT NULL
                    CHECK (period_month BETWEEN 1 AND 12),

    -- Counters (updated atomically)
    tokens_used         BIGINT NOT NULL DEFAULT 0,
    memory_writes       BIGINT NOT NULL DEFAULT 0,
    memory_reads        BIGINT NOT NULL DEFAULT 0,
    embeddings_generated BIGINT NOT NULL DEFAULT 0,
    sessions_created    INTEGER NOT NULL DEFAULT 0,
    api_calls           BIGINT NOT NULL DEFAULT 0,

    -- Quota at time of period start
    token_quota         BIGINT NOT NULL,
    memory_quota        BIGINT NOT NULL,

    -- Billing status
    invoice_id          TEXT,
    invoiced_at         TIMESTAMPTZ,
    invoice_amount_cents INTEGER,

    last_updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(org_id, period_year, period_month)
);

CREATE INDEX idx_usage_counters_org_period
    ON ibex_billing.usage_counters(org_id, period_year, period_month);

-- RLS
ALTER TABLE ibex_billing.usage_counters ENABLE ROW LEVEL SECURITY;
CREATE POLICY usage_counters_isolation ON ibex_billing.usage_counters
    USING (
        org_id = current_setting('app.current_org_id', true)::UUID
        OR current_setting('app.is_service_account', true)::BOOLEAN = true
    );

-- ================================================================
-- TIER LIMITS
-- Configuration for what each tier allows
-- schema-doc: not-migrated — planning sketch; no migration creates this table.
-- ================================================================
CREATE TABLE ibex_billing.tier_limits (
    tier                TEXT PRIMARY KEY
                        CHECK (tier IN ('free', 'pro', 'enterprise')),

    -- Token limits
    monthly_tokens      BIGINT NOT NULL,

    -- Memory limits
    max_memories        BIGINT NOT NULL,
    max_agents          INTEGER NOT NULL,
    max_sessions_per_day INTEGER NOT NULL,

    -- Feature flags
    drift_detection_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    behavioral_fingerprinting   BOOLEAN NOT NULL DEFAULT FALSE,
    directive_versioning        BOOLEAN NOT NULL DEFAULT FALSE,
    marketplace_access          BOOLEAN NOT NULL DEFAULT FALSE,
    federation_enabled          BOOLEAN NOT NULL DEFAULT FALSE,
    sso_enabled                 BOOLEAN NOT NULL DEFAULT FALSE,
    audit_log_retention_days    INTEGER NOT NULL DEFAULT 7,

    -- Rate limits
    requests_per_minute         INTEGER NOT NULL,
    requests_per_day            INTEGER NOT NULL,

    -- Support
    support_level   TEXT NOT NULL
                    CHECK (support_level IN (
                        'community', 'email', 'priority', 'dedicated'
                    )),

    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Insert default tier limits
INSERT INTO ibex_billing.tier_limits VALUES
(
    'free',
    1000000,        -- 1M tokens/month
    10000,          -- 10K memories max
    3,              -- 3 agents
    100,            -- 100 sessions/day
    FALSE, FALSE, FALSE, FALSE, FALSE, FALSE,
    7,              -- 7 days audit log
    60, 1000,       -- 60 rpm, 1000 rpd
    'community'
),
(
    'pro',
    100000000,      -- 100M tokens/month
    1000000,        -- 1M memories max
    50,             -- 50 agents
    10000,          -- 10K sessions/day
    TRUE, TRUE, TRUE, TRUE, FALSE, FALSE,
    30,             -- 30 days audit log
    1000, 50000,    -- 1000 rpm, 50K rpd
    'email'
),
(
    'enterprise',
    9999999999,     -- Unlimited (effectively)
    9999999999,     -- Unlimited
    9999,           -- Unlimited
    9999999,        -- Unlimited
    TRUE, TRUE, TRUE, TRUE, TRUE, TRUE,
    365,            -- 1 year audit log
    10000, 1000000, -- 10K rpm, 1M rpd
    'dedicated'
);
```

---

#### Audit Log

```sql
-- ================================================================
-- AUDIT LOG
-- Append-only compliance log (never updated, only inserted)
-- schema-doc: not-migrated — planning sketch; the applied append-only ledger is
-- ibex_core.privacy_audit_ledger (000037), hash-chained per org.
-- ================================================================
CREATE TABLE ibex_audit.audit_log (
    id              BIGSERIAL,
    org_id          UUID NOT NULL,
    -- Not FK: audit log must survive org deletion

    -- Actor
    user_id         UUID,
    token_id        UUID,
    service_name    TEXT,
    -- Which service performed the action

    -- Action
    action          TEXT NOT NULL,
    -- Examples: 'memory.read', 'directive.promote',
    --           'token.create', 'org.suspend'

    resource_type   TEXT NOT NULL,
    resource_id     UUID,

    -- Request context
    ip_address      INET,
    user_agent      TEXT,
    request_id      UUID,
    trace_id        TEXT,

    -- Result
    success         BOOLEAN NOT NULL,
    error_code      TEXT,
    error_message   TEXT,

    -- Change details
    previous_state  JSONB,
    new_state       JSONB,

    -- Compliance metadata
    data_classification TEXT
                    CHECK (data_classification IN (
                        'public', 'internal',
                        'confidential', 'restricted'
                    )),

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (id, created_at)
    -- Composite PK needed for partitioning
)
PARTITION BY RANGE (created_at);

-- Monthly partitions
-- schema-doc: not-migrated — planning sketch partition of the unapplied audit_log.
CREATE TABLE ibex_audit.audit_log_2024_01
    PARTITION OF ibex_audit.audit_log
    FOR VALUES FROM ('2024-01-01') TO ('2024-02-01');

-- Indexes
CREATE INDEX idx_audit_log_org_id
    ON ibex_audit.audit_log(org_id, created_at DESC);

CREATE INDEX idx_audit_log_user_id
    ON ibex_audit.audit_log(user_id, created_at DESC)
    WHERE user_id IS NOT NULL;

CREATE INDEX idx_audit_log_resource
    ON ibex_audit.audit_log(resource_type, resource_id,
                             created_at DESC)
    WHERE resource_id IS NOT NULL;

-- IMPORTANT: No RLS on audit log
-- Service accounts can write, admins can read their org's logs
-- Super admins can read all logs
-- This is enforced at application layer, not database layer
-- RLS would prevent cross-org forensics during incidents
```

---

#### Database Functions and Triggers

```sql
-- ================================================================
-- UTILITY FUNCTIONS
-- Shared functions used across tables
-- ================================================================

-- Auto-update updated_at on row change
CREATE OR REPLACE FUNCTION ibex_core.set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply to all tables with updated_at
CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON ibex_core.organizations
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON ibex_core.users
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON ibex_core.agents
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

CREATE TRIGGER set_updated_at
    BEFORE UPDATE ON ibex_core.memories
    FOR EACH ROW EXECUTE FUNCTION ibex_core.set_updated_at();

-- Memory version tracking trigger
CREATE OR REPLACE FUNCTION ibex_core.track_memory_version()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO ibex_core.memory_versions (
        memory_id,
        org_id,
        version_number,
        operation,
        previous_content,
        new_content,
        previous_status,
        new_status
    )
    VALUES (
        NEW.id,
        NEW.org_id,
        (
            SELECT COALESCE(MAX(version_number), 0) + 1
            FROM ibex_core.memory_versions
            WHERE memory_id = NEW.id
        ),
        CASE
            WHEN TG_OP = 'INSERT' THEN 'created'
            WHEN OLD.status != NEW.status THEN 'status_changed'
            WHEN OLD.content != NEW.content THEN 'updated'
            ELSE 'updated'
        END,
        OLD.content,
        NEW.content,
        OLD.status,
        NEW.status
    );
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER track_memory_version
    AFTER INSERT OR UPDATE ON ibex_core.memories
    FOR EACH ROW EXECUTE FUNCTION ibex_core.track_memory_version();

-- Agent statistics update function
CREATE OR REPLACE FUNCTION ibex_core.update_agent_stats()
RETURNS TRIGGER AS $$
BEGIN
    UPDATE ibex_core.agents
    SET
        total_memories = (
            SELECT COUNT(*) FROM ibex_core.memories
            WHERE agent_id = NEW.agent_id
            AND status = 'active'
            AND deleted_at IS NULL
        ),
        last_active_at = NOW()
    WHERE id = NEW.agent_id;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER update_agent_memory_stats
    AFTER INSERT ON ibex_core.memories
    FOR EACH ROW EXECUTE FUNCTION ibex_core.update_agent_stats();

-- GDPR deletion function
-- Handles complete data deletion with audit trail
CREATE OR REPLACE FUNCTION ibex_core.gdpr_delete_agent_data(
    p_org_id UUID,
    p_agent_id UUID,
    p_requested_by UUID,
    p_deletion_scope TEXT -- 'all', 'memories_only', 'sessions_only'
)
RETURNS JSONB AS $$
DECLARE
    v_result JSONB;
    v_memories_deleted INTEGER;
    v_sessions_deleted INTEGER;
    v_certificate_id UUID;
BEGIN
    -- Verify requester has permission (application layer also checks)
    IF NOT EXISTS (
        SELECT 1 FROM ibex_core.users
        WHERE id = p_requested_by
        AND org_id = p_org_id
        AND role IN ('owner', 'admin')
        AND deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Insufficient permissions for GDPR deletion';
    END IF;

    -- Delete memories
    IF p_deletion_scope IN ('all', 'memories_only') THEN
        UPDATE ibex_core.memories
        SET
            status = 'deleted',
            content = '[GDPR DELETED]',
            embedding = NULL,
            deleted_at = NOW()
        WHERE agent_id = p_agent_id
        AND org_id = p_org_id
        AND deleted_at IS NULL;

        GET DIAGNOSTICS v_memories_deleted = ROW_COUNT;
    END IF;

    -- Mark sessions
    IF p_deletion_scope IN ('all', 'sessions_only') THEN
        UPDATE ibex_core.sessions
        SET status = 'completed'
        WHERE agent_id = p_agent_id
        AND org_id = p_org_id
        AND status NOT IN ('completed', 'failed');

        GET DIAGNOSTICS v_sessions_deleted = ROW_COUNT;
    END IF;

    -- Generate deletion certificate
    v_certificate_id := gen_random_uuid();

    -- Write to audit log (survives org deletion)
    INSERT INTO ibex_audit.audit_log (
        org_id, user_id, action,
        resource_type, resource_id,
        success, new_state
    ) VALUES (
        p_org_id,
        p_requested_by,
        'gdpr.deletion',
        'agent',
        p_agent_id,
        TRUE,
        jsonb_build_object(
            'certificate_id', v_certificate_id,
            'deletion_scope', p_deletion_scope,
            'memories_deleted', v_memories_deleted,
            'sessions_deleted', v_sessions_deleted,
            'completed_at', NOW()
        )
    );

    v_result := jsonb_build_object(
        'certificate_id', v_certificate_id,
        'memories_deleted', v_memories_deleted,
        'sessions_deleted', v_sessions_deleted,
        'completed_at', NOW()
    );

    RETURN v_result;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;
```

---

#### Migration Strategy

```sql
-- ================================================================
-- ALEMBIC MIGRATION CONFIGURATION
-- Naming convention: {timestamp}_{description}.py
-- Example: 20240115_001_create_organizations.py
-- ================================================================

-- Migration principles:
--
-- 1. NEVER drop columns in same migration as removing usage
--    Phase 1: Add new column, deploy code using both
--    Phase 2: Drop old column (separate migration, separate deploy)
--
-- 2. ALWAYS use CREATE INDEX CONCURRENTLY for large tables
--    Standard CREATE INDEX takes table lock
--    CONCURRENTLY builds without locking (but takes longer)
--
-- 3. ALWAYS add NOT NULL with a DEFAULT for existing tables
--    ALTER TABLE t ADD COLUMN c TEXT NOT NULL DEFAULT 'value';
--    First marks all existing rows with default
--    Then removes default if desired
--
-- 4. LARGE TABLE operations:
--    - Use batched updates (1000 rows at a time)
--    - Run during low traffic
--    - Have rollback plan ready
--
-- 5. FOREIGN KEYS on large tables:
--    Add NOT VALID first (fast, doesn't check existing rows)
--    Then VALIDATE separately (slower, can be done online)
--    ALTER TABLE t ADD CONSTRAINT fk FOREIGN KEY (...) NOT VALID;
--    ALTER TABLE t VALIDATE CONSTRAINT fk;

-- Example migration sequence:
-- 20240101_001_initial_schema.py → Core tables
-- 20240101_002_add_rls_policies.py → Security
-- 20240101_003_seed_tier_limits.py → Reference data
-- 20240115_001_add_memory_pii_fields.py → Feature addition
-- 20240120_001_add_memory_injection_risk.py → Feature addition
```

---

#### Applied tables added after the Phase-2 sketch (migrations 000019–000046)

This section records the tables that exist in [`infra/migrations/postgres/`](../infra/migrations/postgres/) but were missing from this document. Each entry names the migration that creates it, what it is for, the columns that carry the contract, and its tenancy boundary. The migration is authoritative for the complete column list, constraints, and grants; nothing below is invented. `python3 infra/scripts/check-schema-doc.py` fails if a migration table is missing from this section.

##### `ibex_core.memory_conflict_escalations` (migrations `000019`, `000020`)

**Purpose.** Durable `ESCALATE_PENDING` outcomes for the conflict-resolution worker: one row per (new memory, candidate memory) pair that needs an operator decision (ADR-0057). Not a queue — the row is the decision record. Migration `000020` replaces the initial `TEXT` + `CHECK` status with the enum type `ibex_core.memory_conflict_escalation_status` and recreates the pending poll index against that type.

**Key columns.** `id`, `org_id`, `new_memory_id`, `candidate_memory_id`, `conflict_type`, `status` (`ibex_core.memory_conflict_escalation_status`: `pending` / `resolved` / `dismissed`), `subject_key`, `reason`, `created_at`, `resolved_at`, `resolved_by`.

**Tenancy.** RLS enabled and forced; policy `ibex_core.rls_org_visible(org_id)`. Composite FKs `(new_memory_id, org_id)` and `(candidate_memory_id, org_id)` to `memories`, so a row cannot pair two tenants. Worker poll index `(org_id, created_at DESC) WHERE status = 'pending'`; the read path resolves pending rows through `(org_id, new_memory_id)` and `(org_id, candidate_memory_id)` from `000057` / `000058`.

##### `ibex_core.memory_feedback` (migration `000023`)

**Purpose.** Usefulness-vote ledger that feeds memory scoring. One vote per (org, memory, agent); an upsert replaces the prior vote rather than appending.

**Key columns.** `id`, `org_id`, `memory_id`, `agent_id`, `feedback` (`positive` / `negative` / `neutral`), `session_id`, `trace_id`, `notes` (≤ 2000 bytes), `created_at`, `updated_at`.

**Tenancy.** RLS enabled and forced; policy `rls_org_visible(org_id)`. `UNIQUE (org_id, memory_id, agent_id)` is the idempotency key; composite FKs to `memories` and `agents`. `memory_feedback_updated_at` maintains `updated_at`.

##### `ibex_core.organization_invites` (migration `000024`)

**Purpose.** Organization invitation tokens. Only the hash is stored; the raw token is returned once at creation.

**Key columns.** `id`, `org_id`, `email`, `role` (`admin` / `member` / `viewer`), `token_hash`, `expires_at`, `used_at`, `created_by`, `created_at`.

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. `UNIQUE (token_hash)` makes redemption lookup single-row; partial index `(org_id, email) WHERE used_at IS NULL` lists outstanding invites per org.

##### `ibex_core.org_deletion_jobs` (migration `000025`; extended by `000037`, `000045`)

**Purpose.** Thin async status row for org GDPR deletion. Deliberately not a generic job platform — one row per deletion request, plus the store receipts below.

**Key columns.** `id`, `org_id`, `status` (`pending` / `running` / `succeeded` / `failed` / `hold_blocked`), `error`, `created_at`, `updated_at`, `started_at`, `finished_at`, `archived_uri_snapshot` (JSONB, added `000037`).

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. `hold_blocked` is a terminal state the saga never reclaims (`000045`); `archived_uri_snapshot` keeps object-store URIs reachable after the session rows are purged.

##### `ibex_core.provider_credentials` (migration `000027`)

**Purpose.** Org-scoped provider API keys, envelope-encrypted at rest. No plaintext key column exists.

**Key columns.** `id`, `org_id`, `provider_name` (`openai` / `anthropic` / `azure_openai` / `bedrock` / `vllm_self_hosted`), `ciphertext` (nonce ‖ AES-GCM ciphertext including tag), `wrapped_dek`, `encryption_key_id`, `key_hint`, `base_url`, `status` (`active` / `disabled` / `invalid`), `last_validated_at`.

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. `UNIQUE (org_id, provider_name)` allows one credential per provider per org.

##### `ibex_core.org_model_policy_meta` (migration `000032`)

**Purpose.** Durable per-org model-policy epoch, the cache-invalidation fence for the proxy's org-aware registry (F4-016).

**Key columns.** `org_id` (primary key), `epoch` (≥ 1), `updated_at`.

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. The primary key *is* `org_id`; the migration backfills one row per org that already has policies.

##### `ibex_core.user_totp_secrets` (migration `000033`)

**Purpose.** TOTP secrets for operator step-up, envelope-encrypted with the same scheme as provider credentials.

**Key columns.** `org_id`, `user_id`, `ciphertext`, `wrapped_dek`, `encryption_key_id`, `confirmed_at`, `last_used_step` (BIGINT, added `000097`), `created_at`, `updated_at`; primary key `(org_id, user_id)`.

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. The composite primary key makes the user's secret tenant-scoped rather than user-global. `last_used_step` records the last accepted TOTP time step; step-up consumption advances it atomically with a conditional `UPDATE` (`last_used_step IS NULL OR last_used_step < $step`), so a replayed code or an older step is refused and concurrent verifications for the same step yield one winner. Re-enrollment resets it to `NULL`.

##### `ibex_core.operator_action_ledger` (migration `000035`)

**Purpose.** Ledger for operator actions with dual-approval hooks: a destructive action records its preview token, the step-up JWT id, and the second actor when one is required.

**Key columns.** `id`, `org_id`, `actor_user_id`, `action`, `resource_type`, `resource_id`, `preview_token`, `step_up_jti`, `requires_second_actor`, `second_actor_user_id`, `second_actor_at`, `idempotency_key`, `created_at`.

**Tenancy.** RLS enabled and forced; org GUC or the service-account GUC. `UNIQUE (org_id, idempotency_key)` makes a retried action a no-op; index `(org_id, created_at DESC)` serves the Console ledger view.

##### Evidence plane (migration `000036`)

`session_events` is documented above and is created here in its applied form. The eight tables below share one boundary: RLS enabled and forced, policy `ibex_core.rls_evidence_visible(org_id)`, which accepts **only** `app.current_org_id` — there is no forgeable `app.is_service_account` bypass. Cross-org relay work runs as `ibex_service` (`BYPASSRLS`, `NOLOGIN`), which is never granted to `ibex_app`; the outbox claim/recover functions execute only as `ibex_evidence_relay`.

##### `ibex_core.evidence_runs` (migration `000036`)

**Purpose.** One aggregate row per request / OTel trace. Every other evidence row hangs off a run.

**Key columns.** `id`, `org_id`, `agent_id`, `session_id`, `request_id`, `trace_id`, `checkpoint_id`, `turn_id`, `schema_version`, `completeness`, `status`, `error_code`, `capture_mode`, `sample_decision`, `started_at`, `ended_at`.

**Tenancy.** `UNIQUE (id, org_id)` is the composite-FK parent key; `UNIQUE (org_id, request_id)` and `UNIQUE (org_id, trace_id, request_id)` make ingestion idempotent per tenant.

##### `ibex_core.evidence_spans` (migration `000036`)

**Purpose.** Nested OTel-compatible span identity for the work inside a run.

**Key columns.** `id`, `org_id`, `run_id`, `trace_id`, `span_id`, `parent_span_id`, `request_id`, `session_id`, `checkpoint_id`, `operation_kind`, `status`, `error_code`, `attributes` (JSONB), `started_at`, `ended_at`.

**Tenancy.** `UNIQUE (org_id, trace_id, span_id)`; FK `(run_id, org_id)` to `evidence_runs`; index `(org_id, trace_id, parent_span_id)` for tree reconstruction.

##### `ibex_core.evidence_events` (migration `000036`)

**Purpose.** Immutable event identity within a span (a point in time, not a span duration).

**Key columns.** `id`, `org_id`, `run_id`, `span_id`, `trace_id`, `request_id`, `event_name`, `schema_version`, `attributes` (JSONB), `occurred_at`.

**Tenancy.** FK `(run_id, org_id)` to `evidence_runs`; index `(run_id, occurred_at)` orders events inside a run.

##### `ibex_core.evidence_assembly_metrics` (migration `000036`)

**Purpose.** Per-request context-assembly timings, so a slow request can be attributed to budget, directive load, retrieval, ranking, packing, or formatting.

**Key columns.** `id`, `org_id`, `run_id`, `request_id`, `trace_id`, `span_id`, `budget_calculation_ms`, `directive_load_ms`, `hot_memory_retrieval_ms`, `cold_memory_retrieval_ms`, `ranking_ms`, `packing_ms`, `formatting_ms`, `total_ms`, `candidates_evaluated`.

**Tenancy.** `UNIQUE (org_id, request_id)`; FK `(run_id, org_id)`; every duration column has a `>= 0` check.

##### `ibex_core.evidence_score_candidates` (migration `000036`)

**Purpose.** The scoring record for each candidate memory considered for a request — what was retrieved, how it ranked, and why it was excluded.

**Key columns.** `id`, `org_id`, `run_id`, `request_id`, `trace_id`, `memory_id`, `retrieval_rank`, `final_rank`, `delta_rank`, `similarity`, `confidence`, `composite_score`, `score_schema`, `score_components` (JSONB), `exclusion`, `token_estimate`, `category`.

**Tenancy.** FK `(run_id, org_id)`; index `(org_id, request_id)`. `memory_id` is deliberately not an FK: the score record must survive memory deletion.

##### `ibex_core.evidence_directive_snapshots` (migration `000036`)

**Purpose.** Which directive version and content hash were assembled into a request, without storing directive text.

**Key columns.** `id`, `org_id`, `run_id`, `request_id`, `trace_id`, `directive_version_id`, `content_hash`, `schema_version`.

**Tenancy.** `UNIQUE (org_id, request_id)`; FK `(run_id, org_id)`.

##### `ibex_core.evidence_tool_audits` (migration `000036`)

**Purpose.** Sanitised audit of tool calls made during a run: tool name, sanitised arguments, status. Raw arguments are never stored.

**Key columns.** `id`, `org_id`, `run_id`, `request_id`, `trace_id`, `span_id`, `tool_name`, `idempotency_key`, `sanitized_args` (JSONB), `status`, `error_code`.

**Tenancy.** FK `(run_id, org_id)`; index `(org_id, request_id)`.

##### `ibex_core.evidence_outbox` (migration `000036`)

**Purpose.** Transactional outbox for evidence publication to ClickHouse. Rows are written in the same transaction as the evidence row and claimed by the relay daemon.

**Key columns.** `id`, `org_id`, `event_id`, `aggregate_id`, `aggregate_seq`, `schema_version`, `event_type`, `payload` (JSONB), `payload_digest`, `delivery_status` (`pending` / `in_flight` / `delivered` / `failed` / `poison`), `attempts`, `available_at`, `claimed_at`, `last_error`, `delivered_at`, `projection_cleanup_pending` (`BOOLEAN NOT NULL DEFAULT FALSE`, added by migration `000089_relay_cleanup_obligation`).

**Tenancy.** `UNIQUE (org_id, event_id)` and `UNIQUE (org_id, aggregate_id, aggregate_seq)` make redelivery idempotent per tenant. The pending index is deliberately *not* org-prefixed (`available_at, created_at`), because the relay claims across orgs and the fence lives in the SECURITY DEFINER functions, not in the index. Migration `000091_relay_cleanup_backlog_index` adds the concurrent partial index `idx_evidence_outbox_cleanup_pending` on `(org_id) WHERE projection_cleanup_pending` for the `000090` allowlist-scoped cleanup-backlog count; `000092_relay_cleanup_backlog_index_valid` guards its shape and validity (a non-index relation, an `INVALID` index, or a wrong-shape index—including `UNIQUE`/exclusion—is refused and repaired by renaming/dropping the relation or `DROP INDEX CONCURRENTLY`, then `migrate force 90`, then `migrate up` so `000091` rebuilds it).

##### Privacy governance (migration `000037`)

These four tables use `ibex_core.rls_privacy_visible(org_id)`, which accepts only `app.current_org_id` — no service-account bypass, because a forged GUC must not open a privacy ledger.

##### `ibex_core.privacy_audit_ledger` (migration `000037`)

**Purpose.** Append-only, hash-chained privacy audit log. `org_id` has **no** FK, so ledger rows survive org soft-delete and purge.

**Key columns.** `id`, `org_id`, `seq`, `prev_hash`, `row_hash`, `actor_user_id`, `action`, `purpose`, `policy_result`, `object_type`, `object_id`, `fields` (`TEXT[]`), `approval_ref`, `before_hash`, `after_hash`, `correlation_id`, `request_id`, `payload` (JSONB), `created_at`.

**Tenancy.** `UNIQUE (org_id, seq)` orders the chain per org; the trigger `privacy_audit_ledger_no_update_delete` refuses every UPDATE and DELETE. Inserts go through `ibex_core.privacy_audit_append` (SECURITY DEFINER, owned by `ibex_service`), which requires `app.current_org_id` to equal `p_org_id` and takes a per-org advisory lock. `ibex_app` holds `SELECT` only and has no EXECUTE on `privacy_audit_append` (revoked by `000064`). Operator-session agent lifecycle mutations (`activate`/`pause`/`archive`) append through the narrow `ibex_core.operator_agent_audit_append` wrapper added by migration `000098_operator_agent_lifecycle_audit` (SECURITY DEFINER, owned by `ibex_service`, EXECUTE granted to `ibex_app`): it closes over the three operator actions and their paired `status_after`, requires the org GUC to match, checks the actor is a live (`deleted_at IS NULL`) user and the agent exists in that org, and records only identifiers and result metadata (`purpose = 'operator_agent_lifecycle'`, `object_type = 'agent'`).

##### `ibex_core.legal_holds` (migration `000037`)

**Purpose.** Active legal hold that blocks org deletion.

**Key columns.** `id`, `org_id`, `scope` (currently only `org`), `reason` (1–1024 chars), `set_by`, `cleared_by`, `created_at`, `cleared_at`.

**Tenancy.** RLS enabled and forced; `rls_privacy_visible(org_id)`. `legal_holds_one_active_per_scope` is a partial unique index on `(org_id, scope) WHERE cleared_at IS NULL`, so at most one hold is active per org. `ibex_app` may insert and update but not delete.

##### `ibex_core.org_capture_policies` (migration `000037`)

**Purpose.** Per-org (and optional per-agent) capture mode for evidence: `none`, `metadata_only`, `redacted`, or `full`, resolved by ascending `priority`.

**Key columns.** `id`, `org_id`, `agent_id`, `mode`, `priority`, `created_at`, `updated_at`.

**Tenancy.** RLS enabled and forced; `rls_privacy_visible(org_id)`. `UNIQUE NULLS NOT DISTINCT (org_id, agent_id)` allows exactly one org-level row (NULL agent) alongside per-agent rows.

##### `ibex_core.deletion_store_receipts` (migration `000037`)

**Purpose.** Per-store proof that an org deletion actually reached a store: `postgres`, `clickhouse`, `redis`, or `objectstore`.

**Key columns.** `id`, `job_id`, `store`, `scope`, `status` (`pending` / `verified` / `failed` / `not_applicable`), `verified_absent_at`, `idempotency_key`, `error`, `created_at`, `updated_at`.

**Tenancy.** No `org_id` column: the row belongs to `org_deletion_jobs` (`job_id` FK, `ON DELETE CASCADE`), and the policy is an `EXISTS` against the parent job with `rls_privacy_visible(j.org_id)`. `UNIQUE (job_id, store, idempotency_key)` makes a retried store deletion a no-op.

##### Billing (migration `000038`)

`ibex_billing` exists for cost governance. Usage event facts are **not** here — they are ClickHouse `ibex.usage_facts` (no TTL). Org deletion must not cascade-erase these tables (SECURITY.md §11 billing carve-out), which is why every FK is `ON DELETE RESTRICT`. All four use `rls_org_visible(org_id)` with RLS enabled and forced.

##### `ibex_billing.rate_cards` (migration `000038`)

**Purpose.** Org-scoped price catalog. A card is a container; published prices live in its versions.

**Key columns.** `id`, `org_id`, `name`, `currency` (3–8 chars), `status` (`draft` / `published` / `archived`), `created_at`, `updated_at`.

**Tenancy.** `UNIQUE (org_id, name)` and `UNIQUE (id, org_id)` — the latter is the composite-FK parent key used by `rate_card_versions`.

##### `ibex_billing.rate_card_versions` (migration `000038`)

**Purpose.** Immutable published price list for a rate card.

**Key columns.** `id`, `rate_card_id`, `org_id`, `version` (≥ 1), `published_at`, `prices` (JSONB array of `{provider, model_pattern, input_cents_per_1k, output_cents_per_1k}`).

**Tenancy.** `UNIQUE (rate_card_id, version)`; composite FK `(rate_card_id, org_id)` to `rate_cards`. Immutability is enforced by grants: `ibex_app` and `ibex_service` hold `SELECT, INSERT` only — no UPDATE or DELETE.

##### `ibex_billing.budget_periods` (migration `000038`)

**Purpose.** A spending window with a cap and an enforcement mode.

**Key columns.** `id`, `org_id`, `period_start`, `period_end`, `cap_cents`, `spent_cents_cached`, `enforcement_mode` (`alert_only` / `hard_cap`), `created_at`, `updated_at`.

**Tenancy.** `UNIQUE (id, org_id)` is the composite-FK parent key for `enforcement_decisions` and `budget_reservations`. `budget_periods_window` requires `period_end > period_start`; index `(org_id, period_start, period_end)` serves window lookups.

##### `ibex_billing.enforcement_decisions` (migration `000038`)

**Purpose.** Audit trail for every admission decision (`allow` / `deny` / `unavailable`) taken against a budget period.

**Key columns.** `id`, `org_id`, `budget_period_id`, `decision`, `reason`, `request_id`, `remaining_cents`, `created_at`.

**Tenancy.** Composite FK `(budget_period_id, org_id)` with MATCH SIMPLE, so a NULL period skips the FK. Deleting a period clears `budget_period_id` through the SECURITY DEFINER trigger `ibex_billing.clear_enforcement_budget_period_id()` instead of cascading — `org_id` is `NOT NULL` and must survive. Append-only in practice: `SELECT, INSERT` for `ibex_app` and `ibex_service`.

##### `ibex_core.idempotency_ledger` (migration `000043`, extended by `000093`–`000099`)

**Purpose.** Durable claim/finalize ledger for request idempotency (`request-idempotency-core.v1`), first used by session termination admission. Migration `000093` adds the ADR-0104 reconciliation bookkeeping columns and named CHECK constraints as `NOT VALID`, `000094` validates those constraints in a separate transaction, `000095` builds the reconciliation due-row partial index `CONCURRENTLY`, and `000096` guards that index. Migration `000099` adds the reconciliation worker capability role, its six bounded `SECURITY DEFINER` helper functions, and hold-aware `failed_terminal` retention.

**Key columns.** `id`, `organization_id`, `agent_id`, `dedupe_key` (1–256 chars), `request_hash` (64 lowercase hex), `state` (`claimed` / `finalized` / `reconciling` / `failed_terminal`), `status_code`, `response_payload` (BYTEA), `lease_expires_at`, `version`, `created_at`, `updated_at`, plus the reconciliation fields added by migration `000093`: `operation_scope` (nullable, 1–128 chars when set; server-assigned operation identity), `reconcile_attempts` (`INTEGER NOT NULL DEFAULT 0`, ≥ 0), `reconcile_reason` (nullable, ≤ 128 chars), `reconcile_next_attempt_at` (`TIMESTAMPTZ`, nullable), `reconcile_lease_expires_at` (`TIMESTAMPTZ`, nullable), `reconcile_last_error` (nullable, ≤ 256 chars). A row with NULL `operation_scope` (including every legacy row) is never auto-reconciled. `reconciling` and `failed_terminal` rows are never reclaimed as fresh claims.

**Tenancy.** The column is named `organization_id`, not `org_id`; RLS is enabled and forced. Since migration `000063` the policy is `ibex_core.rls_org_visible(organization_id)` (the tenant GUC or the `ibex_service` definer identity), replacing the original inline `NULLIF(current_setting('app.current_org_id', true), '')::uuid` predicate. `UNIQUE (organization_id, agent_id, dedupe_key)` is the idempotency key; `idx_idempotency_ledger_lease` is partial on `state = 'claimed'` and no reaper consumes it. `idx_idempotency_ledger_finalized_updated` is partial on `(updated_at) WHERE state = 'finalized'`, created `CONCURRENTLY` by migration `000085` and guarded by `000086`, which refuses to continue if the index is `INVALID`. A finalized row must carry both `status_code` and `response_payload`. Migration `000093` adds the named CHECK constraints `idempotency_ledger_operation_scope_check`, `idempotency_ledger_reconcile_attempts_check`, `idempotency_ledger_reconcile_reason_check`, `idempotency_ledger_reconcile_last_error_check`, and `idempotency_ledger_reconcile_state_check` (a `CASE` on `state`: `reconciling` requires `lease_expires_at IS NULL` and `reconcile_next_attempt_at IS NOT NULL`; `failed_terminal` requires `lease_expires_at IS NULL`; other states pass), all `NOT VALID` so the additive migration only takes a brief catalog lock and does brief catalog work in one transaction. Migration `000094` validates all five in its own transaction (`SHARE UPDATE EXCLUSIVE`, scanning concurrently with writes), so the validation scan never holds `000093`'s `ACCESS EXCLUSIVE` lock. Migration `000095` builds the partial index `idx_idempotency_ledger_reconcile_due` on `(reconcile_next_attempt_at) WHERE state = 'reconciling'` `CONCURRENTLY` as a single-statement file so writes are not blocked; migration `000096` fails closed if the index exists but is `INVALID` (interrupted build) or is not an index (repair by dropping the relation or `DROP INDEX CONCURRENTLY ibex_core.idx_idempotency_ledger_reconcile_due`, `migrate force 94`, then `migrate up` so `000095` rebuilds it).

**Retention.** Migration `000076` deletes finalized rows after 24 hours through `ibex_core.retention_delete_finalized_idempotency`; migration `000084` makes that function preserve rows whose organization has an active `legal_holds` row (`cleared_at IS NULL`) until the hold is cleared. Migration `000085` adds the partial `idx_idempotency_ledger_finalized_updated` index backing that delete, and `000086` fails closed if the index is `INVALID` (repair by dropping it concurrently, `migrate force 84`, then `migrate up`). A `claimed` row is in-flight work and is never eligible, held or not. Migration `000093` does not change retention, grants, or policies. Migration `000099` adds `ibex_core.retention_delete_terminal_idempotency(p_before timestamptz)`, a `SECURITY DEFINER` function owned by `ibex_service` with `SET search_path = ibex_core, pg_temp`, which deletes `failed_terminal` rows with `updated_at < p_before` (cutoff required and never in the future via `retention_require_cutoff`, sharing `retention_sweep_lock_shared()` with hold creation) unless the row's organization has an active `legal_holds` row (`cleared_at IS NULL`). `claimed`, `reconciling`, and `finalized` rows are never eligible for this window. The `000093` down migration refuses while any `reconciling` or `failed_terminal` row exists; the `000095` down migration drops the index concurrently, and the `000094`/`000096` down migrations are no-ops because validation is not reversible inline and the index is owned by `000095`.

**Reconciliation worker (`000099`).** Migration `000099` creates the `NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT` capability role `ibex_idempotency_reconcile`, granted only to `ibex_worker` (revoked from the other capability roles and explicitly denied `ibex_service`, `ibex_purge`, and `ibex_app` membership), with `USAGE` on `ibex_core`, no direct table grants, and `EXECUTE` on exactly six `SECURITY DEFINER` functions owned by `ibex_service` with `SET search_path = ibex_core, pg_temp` and `EXECUTE` revoked from `PUBLIC`: `idempotency_reconcile_claim(text[], integer, double precision, integer)` validates operation scopes (1–64, non-null), batch size (1–64), lease seconds (0–3600], and max attempts (1–100), then claims a bounded deterministic batch of non-held active-organization rows for the named scopes — expired `claimed` rows transition to `reconciling` (version bump, claim lease cleared, `reconcile_reason = 'lease_expired'`, attempts = 1, next attempt now, reconcile lease set) and due `reconciling` rows are leased again (version bump, attempts incremented and capped at `p_max_attempts + 1`) using `FOR UPDATE SKIP LOCKED`, returning identifiers and reconcile metadata but never `response_payload`; `idempotency_reconcile_retry(uuid, uuid, bigint, timestamptz, text)` clears the reconcile lease and clamps `reconcile_next_attempt_at` to `[NOW(), NOW() + interval '1 hour']`; `idempotency_reconcile_release(uuid, uuid, bigint)` returns `stale` when the fenced reconciling row is not found, `held` when the organization has an active legal hold (clearing the lease and rescheduling now while keeping the row reconciling), and otherwise deletes only that fenced reconciling row and returns `deleted`; `idempotency_reconcile_fail_terminal(uuid, uuid, bigint, text, text)` fences a reconciling row to `failed_terminal` with trimmed reason/error bounded to 128/256 chars; and `idempotency_reconcile_finalize(uuid, uuid, bigint, integer, bytea)` fences a reconciling row to `finalized` with a validated HTTP status (`100`–`599`) and non-null response payload (matching the `000043` finalized invariant; no response byte-length CHECK exists). All fenced transitions match `id` + `organization_id` + `version` + `state = 'reconciling'`. The `000099` down migration drops the six functions, revokes the role grants/membership, and drops the role with cluster-safe `dependent_objects_still_exist` handling, preserving all ledger rows and the `000093`–`000096` schema.

##### `ibex_core.memory_lifecycle_outbox` (migration `000045`, extended by `000074`)

**Purpose.** Redacted memory lifecycle events (`created`, `quarantined`, `content_updated`, `superseded`, `forgotten`, `expired`, `purged`) for a future dedicated lifecycle relay. Provisional substrate (GAP-007), not an accepted contract.

**Key columns.** `id`, `org_id`, `memory_id`, `revision`, `schema_version` (must be 1), `event_type`, `occurred_at`, `available_at`, `attempts`, `locked_until`, `delivered_at`, `erasure_state` (`pending` / `partial` / `complete` / `failed`, default `pending`), `erasure_deadline`.

**Tenancy.** RLS enabled and forced with both `USING` and `WITH CHECK` on `rls_org_visible(org_id)`, so a tenant cannot insert another tenant's event. `org_id` has **no** FK on purpose: purge events must outlive organization row cleanup. `UNIQUE (org_id, memory_id, revision)` gives one event per revision; the pending index is `(available_at, occurred_at, id) WHERE delivered_at IS NULL`. The payload is normalised columns only — no memory content.

**Erasure state (`000074`).** `erasure_state` is the job state of the erasure this row describes, and only the erasure event types (`forgotten`, `purged`, `expired`) ever leave `pending`: the others describe a memory that still exists. `partial` means a store is unproven and a retry can still help; `complete` means every `erasure_store_receipts` row for that revision is `verified` or `not_applicable`; `failed` is terminal, set when `erasure_deadline` passed with a store unproven. `erasure_deadline` is set at the first claim and never extended. Grants are `SELECT, INSERT` for `ibex_app` plus a column-scoped `UPDATE (attempts, locked_until, erasure_state, available_at, delivered_at)` from `000074` (the consumer leases and settles rows as the tenant identity) and `SELECT, INSERT, UPDATE` for `ibex_service`. The column list is the privilege: `org_id`, `memory_id`, `revision` and `event_type` are the row's identity and meaning, so a tenant identity able to rewrite them could forge `erasure_state = 'complete'` on a live `created` row or retarget an erasure. Discovery cannot run as a tenant — the table is RLS-scoped — so `ibex_core.memory_lifecycle_claim_erasure(p_limit, p_lease_seconds, p_deadline_seconds)` is a `SECURITY DEFINER` function owned by `ibex_service` (NOLOGIN, `NOBYPASSRLS` since `000063`) that returns identifiers only and is granted to the `ibex_worker` login, never to `ibex_app`. It reaches every tenant through the `current_user = 'ibex_service'` branch of `rls_org_visible`, not through a role attribute, and it rejects a lease above 3600 s or a deadline above 604800 s regardless of what the caller configured.

##### `ibex_core.memory_revision_ledger` (migration `000101`)

**Purpose.** Provisional append-only history of redacted memory lifecycle transitions (GAP-007, not an accepted contract). The memory write path appends one row per transition alongside its `memory_lifecycle_outbox` event in the same transaction, and the org-purge statement appends the `purged` row in the same statement as the outbox row and memory delete. The outbox remains the delivery/erasure worklist; this ledger is the durable history the operator read consumes.

**Key columns.** `id`, `org_id`, `memory_id`, `revision` (> 0), `schema_version` (must be 1), `event_type` (`created`, `quarantined`, `content_updated`, `superseded`, `forgotten`, `expired`, `purged`), `occurred_at`. The payload is normalized metadata only — no memory content. `UNIQUE (org_id, memory_id, revision)` gives one history row per revision; `org_id` has no FK on purpose so history outlives organization row cleanup.

**Tenancy and grants.** RLS is enabled and forced with both `USING` and `WITH CHECK` on `rls_org_visible(org_id)`, so a tenant can neither read nor append another tenant's rows. `ibex_app` and `ibex_service` hold `SELECT, INSERT`; `ibex_purge` holds `INSERT` only for the purge row. No role holds `UPDATE` or `DELETE`. Migration `000101` backfills existing `memory_lifecycle_outbox` rows with `ON CONFLICT (org_id, memory_id, revision) DO NOTHING`. The `BEFORE UPDATE OR DELETE` trigger `memory_revision_ledger_immutable` calls `ibex_core.memory_revision_ledger_append_only()` (`SET search_path = ibex_core, pg_temp`, `EXECUTE` revoked from `PUBLIC`) and raises `memory revision ledger is append-only` for every identity except the migration owner (`ibex`), which retains direct owner-SQL access for maintenance/test cleanup. The `000101` down migration refuses while any ledger row exists.

##### `ibex_core.budget_reservations` (migration `000046`, extended by `000081`, comments corrected by `000100`)

**Purpose.** Durable admission hold behind `hard_cap` enforcement (`budget-reservation.v1`, provisional). A reservation exists only while the org has an active `hard_cap` period; release and expire keep the row, because it is the accounting record.

**Key columns.** `id`, `organization_id`, `agent_id`, `budget_period_id`, `reservation_key` (1–256 chars), `request_hash` (64 lowercase hex), `state` (`claimed` / `finalized` / `released` / `expired`), `amount_estimated_cents`, `price_input_cents_per_1k`, `price_output_cents_per_1k`, `amount_final_cents`, `finalized_completeness` (`complete` / `estimated`), `lease_expires_at`, `version`, `created_at`, `updated_at`, plus claim-time usage-export fields `provider`, `model`, `rate_card_version` added by `000081`. These three are NULL on pre-`000081` rows and on current Go proxy reservations, which leave the claim-time fields unset by construction (ADR-0106 §1); a reservation missing any of the three claim-time fields is permanently excluded from usage-export events, with no backfill and no fabricated provenance. Migration `000100` corrects the column comments to state this disposition (the `000081` comments incorrectly implied NULL occurred only before `000081`).

**Tenancy.** Column name is `organization_id`; policy `rls_org_visible(organization_id)`, RLS enabled and forced. `UNIQUE (organization_id, agent_id, reservation_key)`; `agent_id` cascades on org teardown, `budget_period_id` does not. Check constraints tie `state` to `amount_final_cents`, `finalized_completeness`, and `lease_expires_at`, so a claim cannot exist without a lease and a finalized row cannot exist without a final amount. No DELETE grant: the reaper only transitions state.

**Legacy provenance inspection (ADR-0106 §1).** Rows lacking claim-time provenance (pre-`000081` rows and current Go proxy reservations) stay in the table for the accounting record and are never backfilled or fabricated into usage-export events. To size that excluded population, run the read-only inspection query below. It is inspection only: it performs no `UPDATE`/`DELETE`, no backfill, and no projection write — the sanitized metric/counter is the worker's runtime accounting for the same disposition.

```sql
-- Read-only inspection (ADR-0106 §1): budget reservations permanently excluded
-- from usage-export events for missing claim-time provenance, grouped by state.
SELECT state, COUNT(*) AS excluded_reservations
  FROM ibex_core.budget_reservations
 WHERE provider IS NULL
    OR model IS NULL
    OR rate_card_version IS NULL
 GROUP BY state
 ORDER BY state;
```

---

#### Erasure provenance and proof (migrations `000072`–`000074`)

A memory forget tombstones PostgreSQL and writes a `memory_lifecycle_outbox` row, but the memory's copies outside PostgreSQL — S3 capture archives, ClickHouse evidence, and the `session_events` row that carried it — were unreachable: nothing in the schema linked a memory to them. Provenance cannot be reconstructed after the fact, so the archiver records the link at write time, the consumer erases each copy, and the erasure path records its proof per store. Both tables use `rls_org_visible(org_id)` with RLS enabled and forced, and neither carries a foreign key to `organizations` or `memories`: they must outlive an org purge, because they are the worklist that drives the external deletions and the evidence that they happened.

##### `ibex_core.memory_artifact_refs` (migration `000072`)

**Purpose.** One row per (memory, store, locator): where a memory's copy lives outside PostgreSQL. Written by the capture archiver in the same transaction as `session_events.archived_to`.

**Key columns.** `id`, `org_id`, `memory_id`, `store` (`objectstore` / `clickhouse` / `session_event`), `locator` (1–1024 chars: an object-store URI, the `ibex.evidence_events.event_id` of the ClickHouse evidence as text, or the `session_events.id` as text), `session_id`, `created_at`.

**Tenancy.** RLS enabled and forced with both `USING` and `WITH CHECK` on `rls_org_visible(org_id)`, so a tenant cannot record another tenant's provenance. `UNIQUE (org_id, memory_id, store, locator)` makes a redelivered capture event a no-op (`ON CONFLICT DO NOTHING`); index `(org_id, memory_id)` serves the erasure read. `ibex_app` holds `SELECT, INSERT` — no `DELETE`: a ref is the only address of an external copy, so deleting one would turn every store it names into `not_applicable` on the next erasure, a one-statement bypass of the proof. The consumer deliberately keeps a ref after a verified erasure: the receipt is the proof and the ref is the address that proof refers to, so there is nothing to retire. `ibex_service` additionally holds `DELETE` for operator-driven cleanup.

##### `ibex_core.erasure_store_receipts` (migration `000073`; store domain extended by `000074`; coverage added by `000080`)

**Purpose.** Per-memory, per-revision, per-store proof that a forget reached that store. The org-level analogue is `deletion_store_receipts` (000037), which is keyed to a deletion job and cannot describe a single memory.

**Key columns.** `id`, `org_id`, `memory_id`, `revision` (≥ 1), `store` (`postgres` / `clickhouse` / `objectstore` / `session_event`), `status` (`pending` / `verified` / `failed` / `not_applicable`), `verified_absent_at`, `idempotency_key`, `error`, `covered_addresses`, `created_at`, `updated_at`. `covered_addresses` (`text[]`) is the locator set that receipt's proof covered; it is nullable with no default and no backfill, and NULL means "covers no address", never "covers everything", so a receipt written before `000080` forces a retry rather than certifying an address it never saw.

**Tenancy.** RLS enabled and forced with both `USING` and `WITH CHECK` on `rls_org_visible(org_id)`. `UNIQUE (org_id, memory_id, revision, store)` gives one receipt per store per revision and is the consumer's idempotency mechanism (`ON CONFLICT ... DO UPDATE`, so a redelivered revision rewrites its receipt instead of adding one); index `(org_id, memory_id)` serves the resume read. `updated_at` is maintained by `ibex_core.set_updated_at()`. Grants: **`ibex_erasure` is the writer** — it holds `SELECT, INSERT, UPDATE` on this table (created and granted by `000075`), and it is the only identity that may create a proof or move one from `pending` to `verified`/`failed`. `ibex_app` holds **`SELECT` only**: `000075` revoked its `INSERT, UPDATE`, because a tenant request path able to write a receipt could forge `verified` for a store it never cleared, and RLS fences the organization, not the verification authority. `ibex_service` holds `SELECT, INSERT, UPDATE, DELETE` for operator-driven cleanup. Neither `ibex_app` nor `ibex_erasure` has `DELETE` — a receipt is the proof, and deleting one erases the record that a store was cleared.

**Statuses.** `verified` carries `verified_absent_at` and means the store confirmed absence — of the addresses in `covered_addresses`, which is why a receipt no longer certifies a copy recorded at a new address after it (a new `session_event` row, a different archive key, a ClickHouse event id). For `cache` and `cache_hot` the locator is a fixed key written once, so a value re-populated at that key keeps the covered address and the receipt settles the store over it; that case is fenced by the forgotten marker and the ZREM-before-check ordering rather than by coverage, and remains a residual. `failed` carries `error` and means the store did not confirm it — an unreachable store is `failed`, never `verified` and never `not_applicable`. `not_applicable` means the memory has no ref for that store, and nothing else — and it is only reachable for a store whose producer records a ref for every copy (`objectstore`, `session_event`). Every status is gated by coverage (`000080`): a `verified` or `not_applicable` receipt settles a store only while the current locator set for that store is a subset of its `covered_addresses`, so `not_applicable` holds only while the locator set is empty; a copy recorded at a new address re-stages the store rather than being certified by the earlier verdict. ClickHouse has no such producer, so the consumer never writes a ClickHouse receipt for a memory with no ClickHouse ref; it makes no ClickHouse claim rather than a false one. `000074` added `session_event` to the store domain: a memory forget erases the `session_events` row that carried it, and that copy needs its own receipt or one store stays unproven.

---

#### Per-org service credentials (migration `000082`)

##### `ibex_core.service_credentials` (migration `000082`)

**Purpose.** Per-org, purpose-bound API-to-AuthService credentials (ADR-0103, amended by ADR-0107, S04 residual). One row per `(org_id, purpose)`: `auth_lifecycle` for `ValidateOperatorSession`, `RevokeOperatorSession`, `ConsumeStepUp`, and `CreateSessionStepUpToken`; `auth_issue` for `IssueOperatorSession`. The stored digest is SHA-256 of a high-entropy (≥ 32 bytes) machine secret, never the plaintext; user PATs remain Argon2id in `ibex_core.tokens`.

**Key columns.** `id`, `org_id` (FK `organizations` `ON DELETE CASCADE`), `purpose` (`auth_lifecycle` / `auth_issue`), `token_hash` (32-byte SHA-256, globally unique), `is_revoked`, `revoked_at`, `created_at`, `updated_at`. `UNIQUE (org_id, purpose)` gives one row per org and purpose (rotation replaces the digest atomically); `idx_service_credentials_org_id` serves tenant-scoped inspection; the partial check enforces the revoked/revoked_at pair.

**Tenancy.** RLS enabled and forced; policy `service_credentials_isolation` calls `ibex_core.rls_org_visible(org_id)` with `USING` and `WITH CHECK`. Only `ibex_service` holds table privileges (`SELECT, INSERT, UPDATE`) and `ibex_purge` holds `SELECT (org_id), DELETE` for the org-deletion purge; `PUBLIC` and the other capability logins have no table grant. `auth_find_service_credential_by_hash(bytea)` is a `SECURITY DEFINER` reader owned by `ibex_service` with `SET search_path = ibex_core, pg_temp`, validates a 32-byte digest, returns active non-revoked rows whose organization is active and not soft-deleted (the Go validator also rejects a non-active org), and grants `EXECUTE` only to `ibex_auth`. `bootstrap_upsert_service_credential(uuid, text, bytea)` is the bootstrap-only definer with a purpose allowlist, named outcomes (`inserted`, `unchanged`, `rotated`, `hash_conflict`, `revoked_refused`, `org_missing`), organization/hash advisory locks and a global hash-conflict guard that never names another authority; its caller (`ibex_bootstrap`) is an installation-level trust boundary that can rotate any existing organization's rows and must be protected accordingly.

##### `ibex_core.service_credential_revocations` (migration `000082`)

**Purpose.** Permanent revocation history for service-credential digests (ADR-0103). The live table keeps one digest per `(org_id, purpose)`, so without this record a rotation would forget that the previous digest was revoked and a later bootstrap could re-mint it. The `service_credentials_revocation_history` trigger records the old digest on every explicit `is_revoked` false → true update, and `bootstrap_upsert_service_credential` refuses any recorded digest with `revoked_refused` for every organization and purpose.

**Key columns.** `token_hash` (32-byte SHA-256 primary key, globally unique), `org_id` (FK `organizations` `ON DELETE CASCADE`), `revoked_at`. `idx_service_credential_revocations_org_id` serves the org-deletion purge.

**Tenancy.** RLS enabled and forced with `USING`/`WITH CHECK` on `rls_org_visible(org_id)`. `ibex_service` holds `SELECT, INSERT`; `ibex_purge` holds `SELECT (org_id), DELETE` for org deletion; `PUBLIC` and the capability logins have no grant. `record_service_credential_revocation()` is a `SECURITY DEFINER` trigger function owned by `ibex_service` with `SET search_path = ibex_core, pg_temp`, so an authorized revoker needs no INSERT grant on the history table.

---

#### Per-agent memory credentials (migrations `000103`, `000104`)

##### `ibex_core.agent_memory_credentials` (migration `000103`)

**Purpose.** Sealed per-`(org_id, agent_id)` memory service credentials (ADR-0108, issue #1148): one row per managed `memory-agent-service` token. The database stores only a wrapped DEK and ciphertext, never the plaintext token or a raw key; bootstrap seals the token and context/worker open it with `IBEX_MEMORY_CREDENTIAL_KEY`.

**Key columns.** `token_id` (UUID PK, FK `ibex_core.tokens(id)` `ON DELETE CASCADE`), `org_id` (FK `organizations` `ON DELETE CASCADE`), `agent_id` (FK `(agent_id, org_id)` to `agents` `ON DELETE CASCADE`), `key_id` (1–64 chars matching `^[a-z0-9][a-z0-9._-]*$`), `wrapped_dek` (`bytea`, 60 bytes: nonce‖AES-GCM(KEK,DEK) over the canonical AAD), `ciphertext` (`bytea`, 29–512 bytes: nonce‖AES-GCM(DEK,token) over the same AAD), `created_at`, `updated_at` (trigger `set_updated_at()`). `UNIQUE (org_id, agent_id)` gives one sealed credential per agent and an org_id-leading index for purge; `token_id` is the primary key.

**Tenancy.** RLS enabled and forced; policy `agent_memory_credentials_isolation` uses `ibex_core.rls_org_visible(org_id)` with `USING` and `WITH CHECK`. Only `ibex_service` holds table privileges (`SELECT, INSERT, UPDATE, DELETE`); `ibex_purge` holds `SELECT (org_id), DELETE` for the org-deletion purge; `PUBLIC` and every capability login have no table grant. Capability logins reach the table only through the `SECURITY DEFINER` functions below, owned by `ibex_service` with `SET search_path = ibex_core, pg_temp`:

- `bootstrap_upsert_agent_memory_token(org, agent, hash, prefix, permissions)` (EXECUTE `ibex_bootstrap`): reconciles one active `service_token` / `memory-agent-service` row per `(org, agent)` (permissions must be 3, `user_id` NULL); outcomes `inserted`, `updated`, `org_missing`, `agent_invalid`, `agent_inactive`, `prefix_conflict`, `revoked_refused`. On `agent_inactive` it revokes the active managed row and deletes its sealed rows; on `revoked_refused` it deletes the sealed row for the revoked token. It never reactivates a revoked managed row.
- `bootstrap_upsert_agent_memory_credential(token_id, org, agent, key_id, wrapped_dek, ciphertext)` (EXECUTE `ibex_bootstrap`): writes the sealed row only for the exact active managed token of an active, non-deleted agent in a non-deleted organization; deletes any stale sealed row for that `(org, agent)` with another token id; outcomes `inserted`, `updated`, `token_invalid`, `org_missing`, `agent_inactive`.
- `bootstrap_reconcile_agent_memory_credentials(org)` (EXECUTE `ibex_bootstrap`): idempotent org-scoped sweep, run every bootstrap run. Revokes active managed tokens whose agent is missing/inactive/deleted and deletes sealed rows not backed by an active managed token for an active agent in an active organization; returns `(revoked_count, deleted_credentials)`.
- `lookup_agent_memory_credential(org, agent)` (EXECUTE `ibex_context`, `ibex_worker`): exact active-credential reader returning `token_id, token_prefix, key_id, wrapped_dek, ciphertext`; NULL input returns zero rows; every token-model predicate (active org, active non-deleted agent, exact type/name/permissions, `user_id IS NULL`, not revoked, not expired) is enforced inside; more than one matching row raises `cardinality_violation` with a constant message.

`ibex_context` is a capability login with `LOGIN`, no memberships, no table grants, `USAGE` on schema `ibex_core`, and `EXECUTE` only on `lookup_agent_memory_credential`. The partial index `idx_tokens_agent_memory_managed (org_id, agent_id) WHERE type = 'service_token' AND name = 'memory-agent-service' AND is_revoked = false` serves the managed-row lookup and sweep.

---

#### Usage export outbox (migration `000081`)

##### `ibex_core.usage_export_outbox` (migration `000081`)

**Purpose.** Durable worker extraction usage-export worklist (ADR-0101, GAP-006 provisional): one immutable event commits atomically with the owning `budget_reservations` finalize so settled spend is not lost between PostgreSQL and ClickHouse. The outbox is a delivery worklist, not the authority: ClickHouse remains the projection, and legacy `ibex.usage_facts` rows and the proxy producer are unchanged. There is no foreign key to `organizations` or `agents`; org deletion explicitly purges the org's rows.

**Key columns.** `event_id` (UUID primary key), `org_id`, `agent_id`, `request_id` (`event_id` as text; 1–128 chars), `provider`, `model`, `original_model`, `fallback_model`, `fallback_reason`, `input_tokens`, `output_tokens`, `total_tokens` (must equal input + output and stay within UInt32), `estimated_cost_cents` (non-negative; `actual_cost_cents` remains NULL in the projection), `rate_card_version`, `completeness` (`partial` / `complete`), `occurred_at`, `status` (`pending` / `in_flight` / `failed` / `poison`), `attempts`, `available_at`, `locked_until`, `last_error` (≤ 256 chars), `created_at`, `updated_at`. Check constraints tie `status = 'in_flight'` to a set `locked_until` and enforce `UNIQUE (org_id, request_id)`; partial indexes serve pending/failed claims and the in-flight lease sweep, with an org/status index for purge inspection.

**Tenancy.** RLS enabled and forced with `USING` and `WITH CHECK` on `rls_org_visible(org_id)`. `ibex_app` holds `INSERT` only for the atomic finalize path; `ibex_service` holds `SELECT, INSERT, UPDATE, DELETE`; `ibex_purge` holds column-scoped `SELECT (org_id)` and `DELETE` for org-deletion purge, which takes the shared org advisory lock alongside delivery. The five bounded `usage_export_outbox_*` functions (`claim_pending`, `begin_delivery`, `ack_delivered`, `mark_failure`, `prune_poison`) are `SECURITY DEFINER` functions owned by `ibex_service` with `SET search_path = ibex_core, pg_temp`; `EXECUTE` is revoked from `PUBLIC` and granted only to the `NOLOGIN NOINHERIT` `ibex_usage_export` capability role, which is granted only to `ibex_worker`. Successful delivery deletes the outbox row; `poison` rows are terminal, inspected, and pruned after the 30-day window. The down migration refuses while any outbox row exists and drops the role only with cluster-safe `dependent_objects_still_exist` handling.

---

#### Worker enqueue outbox (migration `000102`)

##### `ibex_core.worker_enqueue_outbox` (migration `000102`)

**Purpose.** Durable worker-enqueue outbox (ADR-0105, phase 1): `POST /internal/extraction/enqueue` will commit the idempotency finalize and a bounded outbox insert in one org-scoped transaction, then dispatch at-least-once. The unresolved outbox row is both the delivery worklist and the replay identity: while any non-acked row exists (`pending`, `in_flight`, `failed`, `poison`), the request path replays the stored 202 for the same `request_hash` (or returns 409 for a changed body) even after the 24-hour finalized-ledger sweep. There is no `acked` status or column — ack deletes the row, releasing the replay key. No foreign keys to `organizations` or `agents`; org deletion explicitly purges the org's rows.

**Key columns.** `task_id` (UUID primary key), `org_id`, `agent_id`, `session_id`, `dedupe_key` (1–256 chars), `request_hash` (64 lowercase hex; conflict detection only), `payload` (JSONB object, serialized text ≤ 1 MiB), `status` (`pending` / `in_flight` / `failed` / `poison`), `attempts` (0–8), `available_at`, `locked_until`, `last_error` (≤ 256 chars), `created_at`, `updated_at`. `CONSTRAINT worker_enqueue_outbox_org_agent_dedupe_key UNIQUE (org_id, agent_id, dedupe_key)` is the replay key (D2); a CHECK ties `status = 'in_flight'` to a set `locked_until` and every other status to a NULL lease. Partial indexes serve pending/failed claims (`available_at, created_at, task_id`), the in-flight lease sweep (`locked_until`), org/status inspection, and poison age (`updated_at WHERE status = 'poison'`).

**Tenancy and grants.** RLS enabled and forced with `USING`/`WITH CHECK` on `rls_org_visible(org_id)` under policy `worker_enqueue_outbox_isolation`. `ibex_app` holds `INSERT` only; `ibex_service` holds `SELECT, INSERT, UPDATE, DELETE`; `ibex_purge` holds column-scoped `SELECT (org_id)` and `DELETE` for org-deletion purge. The `NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT` capability role `ibex_enqueue_dispatch` is granted only to `ibex_worker` (revoked from the other capability/login roles and explicitly denied `ibex_service`, `ibex_purge`, and `ibex_app` membership), with `USAGE` on `ibex_core`, no direct table grants, and `EXECUTE` on exactly the six dispatch functions. All seven functions below are `SECURITY DEFINER`, owned by `ibex_service`, with `SET search_path = ibex_core, pg_temp`, and `EXECUTE` revoked from `PUBLIC`.

**Dispatch functions (EXECUTE to `ibex_enqueue_dispatch` only).** `worker_enqueue_outbox_claim_pending(integer, double precision)` validates `p_limit` 1–64 and `p_lease_seconds` (0–3600], first sweeps expired `in_flight` rows at `attempts >= 8` to `poison` (clearing `locked_until`, bounding `last_error`, advancing `updated_at`) by selecting the candidates with `FOR UPDATE SKIP LOCKED`, so a concurrently locked expired row does not block claimers and a later claim sweeps it once unlocked, then claims a batch of active-organization rows with `status IN ('pending','failed','in_flight')`, `attempts < 8`, `available_at <= NOW()`, and an expired or NULL lease using `FOR UPDATE SKIP LOCKED`, setting `in_flight`, incrementing `attempts`, setting `locked_until = NOW() + lease`, and returning `task_id, org_id, agent_id, session_id, payload, attempts` with an outer `ORDER BY available_at, created_at, task_id` on the returned rows; `worker_enqueue_outbox_begin_delivery(uuid, uuid, integer)` validates non-null args and attempts 1–8, takes the transaction-scoped org advisory lock shared with org deletion, if the organization is missing/deleted/cancelled returns FALSE without touching rows while an active legal hold exists (`legal_holds.cleared_at IS NULL`) and otherwise deletes that organization's rows and returns FALSE, otherwise locks the matching `in_flight` row at `attempts` and returns whether it was found; `worker_enqueue_outbox_ack_delivered(uuid, uuid, integer)` validates the same bounds and deletes the fenced `in_flight` row, returning whether it deleted one (legal hold does not defer ack, because deferring ack would cause repeated redelivery for the hold lifetime); `worker_enqueue_outbox_mark_failure(uuid, uuid, integer, double precision, text)` validates attempts 1–8 and delay in `[0, 3600]`, fenced-updates the matching `in_flight` row to `failed` with `available_at = NOW() + delay` for attempts < 8 or terminal `poison` with `available_at` unchanged at attempt 8, clears the lease, trims/bounds `last_error` to 256 chars, and returns whether a row matched (backoff/jitter curves are dispatcher configuration; SQL enforces the 3600-second cap and 8-attempt poison fence); `worker_enqueue_outbox_prune_poison(timestamptz)` validates the cutoff via `retention_require_cutoff`, takes `retention_sweep_lock_shared()`, clamps the effective cutoff to `LEAST(p_before, NOW() - INTERVAL '30 days')`, deletes `poison` rows older than that cutoff whose organization has no active legal hold, and returns the deleted count — mirroring `000081`, prune deletes the row (payload gone, replay key released); and `worker_enqueue_outbox_requeue(uuid, uuid)` validates non-null UUIDs, takes the org advisory lock, requires an active organization, and moves only a `poison` row back to `pending` with `attempts = 0`, `available_at = NOW()`, and `locked_until = NULL`, preserving `last_error` (allowed under an active legal hold).

**Replay lookup (EXECUTE to `ibex_app` only, D1).** `worker_enqueue_outbox_lookup(uuid, uuid, text)` validates non-null arguments and `dedupe_key` length 1–256 (SQLSTATE `22023`), requires `NULLIF(current_setting('app.current_org_id', true), '')::uuid = p_org_id` or raises `insufficient_privilege` (`42501`) — a missing, empty, or malformed non-UUID GUC also maps to `42501` rather than `22P02` — joins an active organization (`deleted_at IS NULL AND status <> 'cancelled'`), and returns only `task_id`, `status`, and `request_hash` — never payload, session id, or timestamps. Because `ibex_app` remains `INSERT`-only on the table, this definer is the request path's only read.

**Retention, legal hold, and org deletion.** Poison rows keep their bounded payload for a 30-day recovery window; `worker_enqueue_outbox_prune_poison` cannot prune inside 30 days and defers any row whose organization has an active `legal_holds` row (`cleared_at IS NULL`) until the hold clears. Org deletion deletes `worker_enqueue_outbox` rows by `org_id` in `_PG_PRE_CASCADE` as `ibex_purge`; `begin_delivery` deletes an inactive organization's rows as a second fence and defers that cleanup while the organization has an active legal hold (`cleared_at IS NULL`). The down migration refuses while any row exists (`refusing destructive 000102 rollback while worker_enqueue_outbox rows exist`), then drops the seven functions, policy, table, schema usage, and role with cluster-safe `dependent_objects_still_exist` handling (`DROP ROLE` removes memberships atomically on success; no pre-drop cluster-wide membership revoke is issued).

---

### Failed tasks (worker dead-letter)

Migration `000021`. Durable store for Celery tasks that exhausted retries (m3.5.A.2). Queryable via SQL for operator dashboards; complements Prometheus `ibex_worker_task_dead_letter_total` and optional Flower for live debugging.

```sql
CREATE TABLE ibex_core.failed_tasks (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_name           TEXT NOT NULL,
    task_id             TEXT NOT NULL,
    args                JSONB NOT NULL DEFAULT '[]',
    kwargs              JSONB NOT NULL DEFAULT '{}',
    exception_type      TEXT NOT NULL,
    exception_message   TEXT NOT NULL,
    traceback           TEXT NOT NULL,
    retry_count         INTEGER NOT NULL DEFAULT 0,
    failed_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    org_id              UUID REFERENCES ibex_core.organizations(id) ON DELETE SET NULL
);

CREATE INDEX idx_failed_tasks_failed_at
    ON ibex_core.failed_tasks (failed_at DESC);

CREATE INDEX idx_failed_tasks_org_failed_at
    ON ibex_core.failed_tasks (org_id, failed_at DESC)
    WHERE org_id IS NOT NULL;

CREATE UNIQUE INDEX idx_failed_tasks_task_id
    ON ibex_core.failed_tasks (task_id);
```

**RLS:** disabled (same rationale as the audit-log pattern — cross-org forensics during incidents). Application layer restricts reads to operators; inserts run as `ibex_app` (the former `app.is_service_account` GUC writes were retired by migration `000063`).

**Retention:** migration `000076` scrubs the payload columns at 7 days and deletes rows at 30 days through SECURITY DEFINER functions owned by `ibex_service`; migration `000084` makes both windows preserve rows whose `org_id` has an active legal hold. A row with `org_id IS NULL` belongs to no tenant and stays on the ordinary window.

**Idempotency:** `UNIQUE (task_id)` — duplicate `task_failure` signal delivery does not create duplicate rows.

---

### ClickHouse Schema

#### Phase 2 — `ibex.llm_traces` (canonical)

Applied by migration `infra/migrations/clickhouse/000001_create_llm_traces` ([ADR-0033](../engineering/adr/0033-clickhouse-schema.md)). No prompt/completion content.

```sql
CREATE TABLE IF NOT EXISTS ibex.llm_traces
(
    request_id           String,
    org_id               UUID,
    agent_id             UUID,
    session_id           Nullable(UUID),
    checkpoint_id        Nullable(UUID),
    model                LowCardinality(String),
    provider             LowCardinality(String),
    is_streaming         Bool,
    input_tokens         UInt32,
    output_tokens        UInt32,
    total_tokens         UInt32,
    auth_latency_ms      UInt16,
    directive_latency_ms UInt16,
    provider_ttfb_ms     UInt32,
    total_latency_ms     UInt32,
    status_code          UInt16,
    is_complete          Bool,
    error_code           LowCardinality(String),
    requested_at         DateTime64(3, 'UTC'),
    completed_at         DateTime64(3, 'UTC'),
    event_date           Date MATERIALIZED toDate(requested_at)
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_date)
ORDER BY (org_id, agent_id, requested_at)
TTL event_date + INTERVAL 90 DAY
SETTINGS index_granularity = 8192;
```

#### Phase 2.5 — `ibex.mcp_tool_calls` (G6.M1 / ADR-0050)

Applied by migration `infra/migrations/clickhouse/000002_create_mcp_tool_calls` and expanded by `infra/migrations/clickhouse/000008_mcp_tool_calls_rich_audit`. Metadata only — no tool argument, prompt, result, or memory content columns. Phase 3.5.E.4 must expand, not recreate.

```sql
CREATE TABLE IF NOT EXISTS ibex.mcp_tool_calls
(
    request_id   String,
    org_id       UUID,
    agent_id     Nullable(UUID),
    tool_name    LowCardinality(String),
    latency_ms   UInt32,
    success      Bool,
    error_code   LowCardinality(String),
    requested_at DateTime64(3, 'UTC'),
    event_date   Date MATERIALIZED toDate(requested_at),

    -- Added by 000008_mcp_tool_calls_rich_audit (all defaulted for existing writers)
    tool_version          LowCardinality(String) DEFAULT '',
    descriptor_hash       String DEFAULT '',
    scope                 LowCardinality(String) DEFAULT '',
    scope_ok              Bool DEFAULT false,
    decision              LowCardinality(String) DEFAULT '',
    principal_id          String DEFAULT '',
    token_id              String DEFAULT '',
    policy_source         LowCardinality(String) DEFAULT '',
    policy_snapshot_id    String DEFAULT '',
    policy_snapshot_digest String DEFAULT '',
    policy_epoch          Int64 DEFAULT 0
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_date)
ORDER BY (org_id, requested_at, request_id)
TTL event_date + INTERVAL 90 DAY
SETTINGS index_granularity = 8192;
```

#### Future ClickHouse tables (Phase 3+)

The following sketches (`inference_traces`, billing MVs, etc.) are **not** applied in Phase 2. Kept for planning only.

```sql
-- ================================================================
-- INFERENCE TRACES (future — richer than Phase 2 llm_traces)
-- ================================================================
CREATE TABLE inference_traces (
    -- Identifiers
    trace_id            UUID,
    org_id              UUID,
    agent_id            UUID,
    session_id          UUID,
    user_id             Nullable(UUID),

    -- Request details
    model               String,
    prompt_tokens       UInt32,
    completion_tokens   UInt32,
    total_tokens        UInt32,
    prompt_hash         String,
    -- SHA-256 of prompt for deduplication analysis
    -- (not the actual prompt - privacy)

    -- Context assembly
    directive_version_id    Nullable(UUID),
    memories_retrieved      UInt8,
    memory_ids              Array(UUID),
    context_tokens_used     UInt16,
    context_budget_tokens   UInt16,

    -- Performance
    total_latency_ms        UInt32,
    provider_latency_ms     UInt32,
    proxy_overhead_ms       UInt16,
    context_assembly_ms     UInt16,
    auth_validation_ms      UInt8,
    rate_limit_check_ms     UInt8,

    -- Result
    status                  Enum8(
                                'success' = 1,
                                'error' = 2,
                                'timeout' = 3,
                                'rate_limited' = 4,
                                'auth_failed' = 5
                            ),
    error_type              Nullable(String),
    error_message           Nullable(String),

    -- Provider info
    provider                String,  -- 'openai', 'anthropic', etc.
    provider_request_id     Nullable(String),

    -- Client info
    sdk_language            Nullable(String),
    sdk_version             Nullable(String),

    -- Streaming
    is_streaming            UInt8,  -- Boolean as UInt8
    stream_chunks           Nullable(UInt16),

    -- Cost estimation
    estimated_cost_cents    Nullable(Decimal(10,6)),

    -- Timestamp
    created_at              DateTime64(3)
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(created_at)
ORDER BY (org_id, agent_id, created_at)
TTL created_at + INTERVAL 90 DAY
SETTINGS index_granularity = 8192;

-- Materialized view: hourly aggregates for fast dashboard queries
CREATE MATERIALIZED VIEW inference_traces_hourly
ENGINE = SummingMergeTree()
ORDER BY (org_id, agent_id, hour)
AS SELECT
    org_id,
    agent_id,
    toStartOfHour(created_at) AS hour,
    count() AS total_requests,
    sum(prompt_tokens) AS total_prompt_tokens,
    sum(completion_tokens) AS total_completion_tokens,
    avg(total_latency_ms) AS avg_latency_ms,
    quantile(0.95)(total_latency_ms) AS p95_latency_ms,
    countIf(status = 'success') AS success_count,
    countIf(status = 'error') AS error_count
FROM inference_traces
GROUP BY org_id, agent_id, hour;

-- ================================================================
-- BILLING EVENTS
-- Immutable record of every billable action
-- ================================================================
CREATE TABLE billing_events (
    org_id              UUID,
    event_type          Enum8(
                            'token_usage' = 1,
                            'memory_write' = 2,
                            'memory_read' = 3,
                            'embedding_generated' = 4,
                            'session_created' = 5,
                            'api_call' = 6
                        ),
    quantity            UInt64,
    unit                String,  -- 'tokens', 'memories', 'requests'

    -- Cost calculation inputs
    unit_price_cents    Decimal(10,6),
    total_cost_cents    Decimal(10,2),

    -- Context
    agent_id            Nullable(UUID),
    session_id          Nullable(UUID),
    trace_id            Nullable(UUID),

    -- Metadata
    metadata            String,  -- JSON

    -- Billing period
    billing_period      String,  -- 'YYYY-MM' format

    created_at          DateTime64(3)
)
ENGINE = MergeTree()
PARTITION BY billing_period
ORDER BY (org_id, created_at)
SETTINGS index_granularity = 8192;
-- No TTL: billing records kept forever

-- ================================================================
-- MEMORY ACCESS LOG
-- Track which memories are retrieved and when
-- ================================================================
CREATE TABLE memory_access_log (
    org_id          UUID,
    agent_id        UUID,
    session_id      UUID,
    memory_id       UUID,
    trace_id        UUID,

    -- Access context
    access_type     Enum8('retrieved' = 1, 'pinned' = 2,
                          'injected' = 3),
    retrieval_rank  UInt8,
    retrieval_score Float32,
    relevance_score Float32,
    recency_score   Float32,
    usefulness_score Float32,

    -- Feedback
    feedback        Nullable(Enum8('positive' = 1, 'negative' = 2,
                                    'neutral' = 3)),
    feedback_at     Nullable(DateTime64(3)),

    created_at      DateTime64(3)
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(created_at)
ORDER BY (org_id, agent_id, memory_id, created_at)
TTL created_at + INTERVAL 90 DAY;

-- ================================================================
-- API REQUEST LOG
-- All API server requests (not proxy - that's inference_traces)
-- ================================================================
CREATE TABLE api_request_log (
    org_id          Nullable(UUID),
    user_id         Nullable(UUID),
    request_id      UUID,
    trace_id        String,

    -- Request
    method          String,
    path            String,
    status_code     UInt16,
    request_size_bytes UInt32,
    response_size_bytes UInt32,

    -- Performance
    duration_ms     UInt32,
    db_queries      UInt8,
    db_duration_ms  UInt16,
    cache_hits      UInt8,
    cache_misses    UInt8,

    -- Client
    ip_address      String,
    user_agent      Nullable(String),

    created_at      DateTime64(3)
)
ENGINE = MergeTree()
PARTITION BY toYYYYMM(created_at)
ORDER BY (org_id, created_at)
TTL created_at + INTERVAL 30 DAY;
```

---

### Redis Data Structures

```text
================================================================
REDIS KEY PATTERNS AND DATA STRUCTURES
================================================================

Authentication:
  Key:   auth:bloom_filter
  Type:  Bloom filter (RedisBloom)
  Use:   Fast invalid token rejection
  Size:  Dynamic (scales with token count)

  Key:   auth:token:{sha256_hash}
  Type:  String (JSON)
  TTL:   30 seconds
  Value: {"org_id":"...","permissions":123,"expires_at":"..."}
  Use:   Validated token cache

  Key:   auth:revoked:{token_id}
  Type:  String
  TTL:   Until token would have expired + 1 hour
  Value: "1"
  Use:   Token revocation (checked even if in bloom filter)

Rate Limiting (m4.B.1 hierarchical RPM; counters are fail-open):
  Key:   ratelimit:{org_id}:rpm:{unix_minute}
  Type:  String (integer counter)
  TTL:   ~60 seconds
  Use:   Per-org current-minute RPM counter (proxy Lua + Management API live read)

  Key:   ratelimit:{org_id}:agent:{agent_id}:rpm:{unix_minute}
  Type:  String (integer counter)
  TTL:   ~60 seconds
  Use:   Per-agent current-minute RPM counter

  Key:   ratelimit:global:rpm:{unix_minute}
  Type:  String (integer counter)
  TTL:   ~60 seconds
  Use:   Deployment-wide RPM ceiling

  Channel: ratelimit_config_updates:{org_id}
  Type:  Pub/Sub
  Payload: {"v":1,"org_id":"<uuid>"}
  Use:   Management API PATCH notifies proxy config subscriber (m4.B.2); 30s poll is backup

  Channel: model_policy_updates:{org_id}
  Type:  Pub/Sub
  Payload: {"v":1,"org_id":"<uuid>"}
  Use:   Management API model-policy write notifies proxy OrgAwareRegistry cache (m4.C.2); 60s TTL backup

Chat Idempotency (m2.1.6):
  Key:   idempotency:{org_id}:{key}
  Type:  String (JSON: v, state, fingerprint, status, body)
  TTL:   pending claim ~9m; completed record 24h (IBEX_IDEMPOTENCY_TTL)
  Use:   Client Idempotency-Key claim/commit for non-streaming chat; org from verified token

Hot Memory Cache:
  Key:   {org_id}:hot_memories:{agent_id}
  Type:  Sorted set
  TTL:   3600 seconds (1 hour)
  Score: composite_score (recency × relevance × usefulness)
  Member: memory_id
  Use:   Top memories for this agent sorted by relevance

  Key:   {org_id}:memory:{memory_id}
  Type:  Hash (RedisJSON)
  TTL:   3600 seconds
  Value: {id, content, category, confidence, ...}
  Use:   Full memory object cache (avoids DB reads)

  Key:   {org_id}:memory_embedding:{memory_id}
  Type:  String (binary float array)
  TTL:   86400 seconds (24 hours)
  Use:   Cached embedding (expensive to recompute)

Directive Cache:
  Key:   {org_id}:directive:{agent_id}
  Type:  String (typed JSON envelope)
  TTL:   60 seconds (default; configurable via IBEX_DIRECTIVE_CACHE_TTL)
  Value: {"v":1,"content":"...","injection_mode":"system_first","version_id":"<uuid>"}
         - v: serialization envelope version (forward-compat; not the directive revision)
         - content: active directive text
         - injection_mode: system_first | system_append | user_prepend
         - version_id: directive_versions.id of the active revision
  Use:   Hot path: directive retrieved on every request

  Key:   {org_id}:directive_version:{agent_id}
  Type:  String (UUID)
  TTL:   60 seconds (default; same TTL as directive cache when used)
  Value: Current active directive version ID
  Use:   Version tracking for cache invalidation

Session State:
  Key:   session:{session_id}:heartbeat
  Type:  String (timestamp)
  TTL:   30 seconds (refreshed by heartbeat)
  Value: Unix timestamp of last heartbeat
  Use:   Detect dead sessions

  Key:   session:{session_id}:state
  Type:  Hash
  TTL:   86400 seconds (refreshed on activity)
  Fields: {status, checkpoint_seq, loop_count, ...}
  Use:   Real-time session state

Pub/Sub Channels:
  Channel: directive_updates:{org_id}
  Message: {"agent_id":"...", "new_version_id":"..."}
  Use:   Notify proxies of directive changes

  Channel: token_revocations
  Message: {"token_hash":"...", "token_id":"..."}
  Use:   Immediate token revocation across all proxies

Message Queues (Redis Streams):
  Stream:  memory_extraction_jobs
  Fields:  {trace_id, session_id, agent_id, org_id}
  Groups:  memory_extractors
  Use:     Queue memory extraction after each LLM call

  Stream:  conflict_detection_jobs
  Fields:  {memory_id, candidate_ids[], org_id}
  Groups:  conflict_detectors
  Use:     Queue conflict resolution

  Stream:  notification_jobs
  Fields:  {type, recipient_id, data, org_id}
  Groups:  notification_workers
  Use:     Queue notifications

  Stream:  fingerprint_jobs
  Fields:  {agent_id, org_id, trace_count}
  Groups:  fingerprint_workers
  Use:     Queue behavioral fingerprint computation

Billing:
  Key:   {org_id}:usage:{YYYY-MM}:{event_type}
  Type:  String (integer counter)
  TTL:   90 days after month ends
  Use:   Real-time usage counter (synced to PostgreSQL)

Agent Statistics:
  Key:   {org_id}:agent_stats:{agent_id}
  Type:  Hash
  TTL:   3600 seconds
  Fields: {total_memories, active_sessions, last_active}
  Use:   Dashboard display without DB query
```

---

### Index Strategy Summary

```text
QUERY PATTERN → INDEX → REASONING

"All active memories for agent X":
  → idx_memories_agent_active (org_id, agent_id) WHERE active
  → Partial index (status='active') keeps it small and fast

"Find memory by content hash (dedup check)":
  → idx_memories_org_agent_content_hash_active (org_id, agent_id, content_hash)
    WHERE status='active' AND deleted_at IS NULL
  → Exact lookup / uniqueness for live rows (ADR-0055)
  → Non-unique idx_memories_content_hash remains for historical scans

"Vector similarity search for top-K memories":
  → idx_memories_embedding_hnsw (cosine ops; active + not deleted)
  → ANN search via VectorStore.search; near-dup uses min_similarity=0.92

"Full-text search across memory content":
  → idx_memories_search_vector USING gin
  → tsvector supports stemming, stop words, ranking

"Recent sessions for agent (dashboard)":
  → idx_sessions_recent (org_id, agent_id, started_at DESC)
  → Dashboard loads recent sessions frequently

"Find stale sessions (heartbeat monitor)":
  → idx_sessions_heartbeat (last_heartbeat_at) WHERE active
  → Background job runs every 30s, must be fast

"Latest valid checkpoint for session":
  → idx_checkpoints_latest_valid (session_id, sequence DESC)
  → Called on session resume, must be instant

"Open drift alerts for org":
  → idx_drift_alerts_open (org_id, status) WHERE open
  → Dashboard notification count query

"Billing usage for period":
  → idx_usage_counters_org_period (org_id, year, month)
  → Billing queries by period
```
