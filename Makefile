ifeq ($(OS),Windows_NT)
BASH := C:/Program Files/Git/bin/bash.exe
else
BASH := bash
endif

DEV_TOOL := infra/scripts/dev-tool.sh

.PHONY: help setup setup-check check check-tools env-doctor stack-init readiness lint-docs lint-go security-scan repo-guards check-schema-doc reproducibility-check slo-rules-check proto-lint proto-breaking api-breaking proto-gen proto-test proto-test-integration test-integration test-integration-auth test-embedder test-authclient test-mcp-memory test-memory test-memory-integration test-worker test-worker-integration test-clickhouse-migrate test-clickhouse-migrate-integration coverage-embedder-gate coverage-mcp-memory-gate coverage-memory-gate coverage-worker-gate memory-bench memory-bench-smoke coverage-report coverage-gate coverage-responsepipeline-gate compose-dev-up compose-dev-down compose-dev-reset compose-dev-logs compose-dev-ps compose-test-up compose-test-down observability-up observability-down observability-smoke observability-traffic observability-live-verify alert-delivery-test db-migrate db-migrate-down db-version db-seed db-repair-token-fks clickhouse-migrate clickhouse-migrate-down clickhouse-version dev-smoke dev-smoke-live e2e-wave2b-token-fks e2e-phase25 e2e-smoke-p3-memory e2e-smoke-p3.5 verify-phase15 verify-phase25 mcp-conformance worker-dev worker-beat-dev worker-ping v1-secrets v1-up v1-down v1-migrate v1-provision v1-logs v1-ps v1-bootstrap-pat v1-smoke v1-backup v1-restore v1-pitr test-v1-redis-rotation test-v1-journey test-dev-tool v1-journey

help: ## Show available commands
	@"$(BASH)" "$(DEV_TOOL)" help

setup: ## Provision tools, dependencies, stacks, migrations, and readiness
	@"$(BASH)" "$(DEV_TOOL)" setup

setup-check: ## Verify tools only; do not install dependencies or start stacks
	@"$(BASH)" infra/scripts/setup.sh --check

check: ## Run the fast contributor environment gate
	@"$(BASH)" "$(DEV_TOOL)" repo-guards
	@"$(BASH)" "$(DEV_TOOL)" lint-docs
	@"$(BASH)" "$(DEV_TOOL)" security-scan
	@"$(BASH)" "$(DEV_TOOL)" check-tools
	@"$(BASH)" "$(DEV_TOOL)" readiness

check-tools: ## Verify installed tools against infra/tool-versions.conf
	@"$(BASH)" "$(DEV_TOOL)" check-tools

env-doctor: ## Diagnose runtime, network, ports, DNS, and injected telemetry
	@"$(BASH)" "$(DEV_TOOL)" env-doctor

stack-init: ## Initialize buckets and run direct service readiness probes (PROFILE=dev|test)
	@"$(BASH)" "$(DEV_TOOL)" stack-init "$(if $(PROFILE),$(PROFILE),dev)"

readiness: ## Run direct service readiness probes (PROFILE=dev|test)
	@"$(BASH)" "$(DEV_TOOL)" readiness "$(if $(PROFILE),$(PROFILE),dev)"

lint-docs: ## Run markdownlint using the repo configuration
	@"$(BASH)" "$(DEV_TOOL)" lint-docs

lint-go: ## Run golangci-lint on packages and Go services (depguard + base + complexity)
	@"$(BASH)" infra/scripts/ensure-origin-main.sh
	golangci-lint run --config .golangci.depguard.yml ./packages/...
	golangci-lint run --config .golangci.yml ./packages/... ./services/auth/... ./services/proxy/... ./services/relay/...
	golangci-lint run --config .golangci.complexity.yml ./packages/... ./services/auth/... ./services/proxy/... ./services/relay/...

security-scan: ## Run gitleaks locally if installed
	@"$(BASH)" "$(DEV_TOOL)" security-scan

repo-guards: ## Run repository layout and hygiene guards
	@"$(BASH)" "$(DEV_TOOL)" repo-guards
	python3 infra/scripts/check-schema-doc.py

check-schema-doc: ## Fail when engineering/DATABASE_SCHEMA.md drifts from the Postgres migrations
	python3 infra/scripts/check-schema-doc.py
	python3 infra/scripts/test_check_schema_doc.py

reproducibility-check: ## Fail when a published benchmark artifact cannot support its claim
	@"$(BASH)" "$(DEV_TOOL)" reproducibility-check

slo-rules-check: ## Validate Prometheus rules, SLO alert severity/runbook coverage, and the synthetic burn
	@"$(BASH)" infra/scripts/slo-rules-check.sh

proto-lint: ## Run Buf lint for protobuf contracts
	@"$(BASH)" "$(DEV_TOOL)" proto-lint

proto-breaking: ## Run Buf breaking checks against main
	@"$(BASH)" "$(DEV_TOOL)" proto-breaking

api-breaking: ## Diff the OpenAPI snapshot against a git baseline (BASE=origin/main; a tag selects release mode)
	@"$(BASH)" "$(DEV_TOOL)" api-breaking '$(subst ','\'',$(if $(value BASE),$(value BASE),origin/main))'

proto-gen: ## Generate protobuf stubs locally (output gitignored)
	@"$(BASH)" "$(DEV_TOOL)" proto-gen

proto-test: ## Run protobuf contract unit tests
	@"$(BASH)" "$(DEV_TOOL)" proto-test

proto-test-integration: ## Run protobuf contract integration tests (requires buf)
	@"$(BASH)" "$(DEV_TOOL)" proto-test-integration

test-integration: ## Run all Go integration tests (-tags=integration)
	@"$(BASH)" "$(DEV_TOOL)" test-integration

test-integration-auth: ## Run AuthService-backed auth/proxy integration tests
	@"$(BASH)" "$(DEV_TOOL)" test-integration-auth

test-embedder: ## Run Python embedder service unit tests (services/embedder)
	@"$(BASH)" infra/scripts/embedder-test-ci.sh

test-authclient: ## Run shared authclient package unit tests (packages/authclient)
	@"$(BASH)" infra/scripts/authclient-test-ci.sh

test-memory: ## Run Python memory service unit tests (services/memory)
	@"$(BASH)" infra/scripts/memory-test-ci.sh

test-memory-integration: ## Run memory PgVectorStore integration tests (needs Postgres + migrate)
	@"$(BASH)" infra/scripts/memory-integration-test-ci.sh

test-release-manifest: ## Run release manifest generator tests
	uv run --no-project --no-build --with-requirements infra/scripts/release-manifest-test-requirements.txt python3 infra/scripts/test_release_manifest.py

bundle-smoke: ## Run the memory-context bundle smoke (Docker/Podman required)
	bash infra/scripts/bundle-smoke.sh

test-worker: ## Run Python worker service unit tests (services/worker)
	@"$(BASH)" infra/scripts/worker-test-ci.sh

test-worker-integration: ## Run worker Redis integration tests (needs Redis)
	@"$(BASH)" infra/scripts/worker-integration-test-ci.sh

memory-bench-smoke: ## Run memory HNSW bench at 10K (needs Postgres + migrate)
	@MEMORY_BENCH_SIZES="10000" "$(BASH)" infra/scripts/memory-bench.sh

memory-bench: ## Run memory HNSW benches at 10K/100K (needs Postgres + migrate; 1M is CI-only)
	@"$(BASH)" infra/scripts/memory-bench.sh

test-mcp-memory: ## Run Python mcp-memory service unit tests (services/mcp-memory)
	@"$(BASH)" infra/scripts/mcp-memory-test-ci.sh

test-clickhouse-migrate: ## Run ClickHouse migration unit tests (repo root; not from services/mcp-memory)
	@"$(BASH)" infra/scripts/clickhouse-migrate-test-ci.sh

test-clickhouse-migrate-integration: ## Run ClickHouse migration integration tests (requires compose-test ClickHouse)
	@"$(BASH)" infra/scripts/clickhouse-migrate-test-integration-ci.sh

coverage-embedder-gate: ## Fail if embedder app coverage is below MIN_COVERAGE (default 95)
	@"$(BASH)" infra/scripts/coverage-embedder-gate.sh

coverage-memory-gate: ## Fail if memory app coverage is below MIN_COVERAGE (default 90)
	@"$(BASH)" infra/scripts/coverage-memory-gate.sh

coverage-worker-gate: ## Fail if worker app coverage is below MIN_COVERAGE (default 90)
	@"$(BASH)" infra/scripts/coverage-worker-gate.sh

coverage-mcp-memory-gate: ## Fail if mcp-memory app coverage is below MIN_COVERAGE (default 90)
	@"$(BASH)" infra/scripts/coverage-mcp-memory-gate.sh

coverage-report: ## Generate unit (+ integration if POSTGRES_TEST_DSN set) coverage report
	@"$(BASH)" infra/scripts/coverage-report.sh

coverage-gate: ## Fail if merged coverage profile is below MIN_COVERAGE (default 80)
	@"$(BASH)" infra/scripts/coverage-gate.sh coverage-go-merged.out

coverage-responsepipeline-gate: ## Fail if scoped response-pipeline coverage is below MIN_COVERAGE (default 95)
	@"$(BASH)" infra/scripts/coverage-responsepipeline-gate_test.sh
	@"$(BASH)" infra/scripts/coverage-responsepipeline-gate.sh

compose-dev-up: ## Start local development dependencies
	@"$(BASH)" "$(DEV_TOOL)" compose-dev-up

compose-dev-down: ## Stop local development dependencies
	@"$(BASH)" "$(DEV_TOOL)" compose-dev-down

compose-dev-reset: ## Stop dev stack and delete volumes (fresh Postgres data)
	@"$(BASH)" "$(DEV_TOOL)" compose-dev-reset

compose-dev-logs: ## Tail local development dependency logs
	@"$(BASH)" "$(DEV_TOOL)" compose-dev-logs

compose-dev-ps: ## Show local development dependency status
	@"$(BASH)" "$(DEV_TOOL)" compose-dev-ps

compose-test-up: ## Start minimal test dependencies
	@"$(BASH)" "$(DEV_TOOL)" compose-test-up

compose-test-down: ## Stop minimal test dependencies
	@"$(BASH)" "$(DEV_TOOL)" compose-test-down

v1-secrets: ## Generate the v1-single-node .env and file secrets (never prints values)
	@set -e; \
		redis_conf="$${IBEX_V1_SECRETS_DIR:-infra/compose/v1-single-node/secrets}/redis.conf"; \
		env_file="$${IBEX_V1_ENV_FILE:-infra/compose/v1-single-node/.env}"; \
		applied="$$(dirname "$$env_file")/.redis-conf-applied"; \
		"$(BASH)" infra/scripts/gen-v1-secrets.sh; \
		if [ ! -s "$$redis_conf" ]; then echo 'redis.conf missing after generation' >&2; exit 1; fi; \
		active=$$(sha256sum "$$redis_conf" | awk '{print $$1}'); \
		recorded=$$(cat "$$applied" 2>/dev/null || true); \
		if [ -n "$$active" ] && [ -n "$$recorded" ] && [ "$$active" != "$$recorded" ]; then \
			echo 'redis.conf changed; a running redis keeps the previous password until make v1-up applies it'; \
		fi

test-v1-redis-rotation: ## Test the redis.conf rotation recreate logic with fake hooks
	@"$(BASH)" infra/scripts/test-v1-redis-rotation.sh

test-v1-journey: ## Test the C2b/B2 journey lock, wiring, preflight and Python decisions
	@"$(BASH)" infra/scripts/test-journey-lock.sh
	@"$(BASH)" infra/scripts/test-journey-wiring.sh
	@"$(BASH)" infra/scripts/test-journey-preflight.sh
	python3 -m unittest discover -s infra/tests/journey_rules -t infra/tests/journey_rules -q
	python3 -m unittest discover -s infra/tests/compose_image_plan -t infra/tests/compose_image_plan -q

test-dev-tool: ## Test dev-tool.sh bootstrap, plan and pg helpers (check-tools needs the pinned toolchain)
	@"$(BASH)" infra/scripts/test-dev-tool.sh

v1-up: ## Start the v1-single-node supported profile and wait for every service
	@# Idempotent: creates .env when absent, fills missing secrets, and never
	@# overwrites a non-empty value without --force. Images are rebuilt so an
	@# upgrade cannot run the previous checkout's binaries or embedded migrations.
	@# IBEX_V1_SKIP_BUILD=1 skips that rebuild: the rollback path retags recorded
	@# image IDs and a rebuild would replace the images being recovered. The
	@# flag is honoured here and by `v1 up`, so a documented skip actually skips.
	@# The redis.conf rotation state is durable across the two supported
	@# invocations (`make v1-secrets` then `make v1-up`, or `make v1-up` alone).
	@# The applied digest lives next to the generated `.env`, outside the secrets
	@# directory the generator sweeps to 0444, so the next start can rewrite it.
	@# A changed active digest forces one recreate; a running redis with no
	@# digest is treated as changed rather than trusted. The build runs before
	@# the recreate so a missing image cannot fail the targeted start.
	@# Capture the digest after the build and immediately before the containers
	@# start: that is the file redis loads. The marker is written only from this
	@# value, and only when the file is unchanged after startup, so a rotation
	@# during the build is recorded and one during startup forces a recreate.
	@set -e; \
		redis_conf="$${IBEX_V1_SECRETS_DIR:-infra/compose/v1-single-node/secrets}/redis.conf"; \
		env_file="$${IBEX_V1_ENV_FILE:-infra/compose/v1-single-node/.env}"; \
		applied="$$(dirname "$$env_file")/.redis-conf-applied"; \
		case "$$applied" in "$$(dirname "$$redis_conf")"/*) \
			echo 'applied digest must not live in the secrets directory' >&2; exit 1 ;; esac; \
		"$(BASH)" infra/scripts/gen-v1-secrets.sh; \
		if [ ! -s "$$redis_conf" ]; then echo 'redis.conf missing after generation; refusing to start' >&2; exit 1; fi; \
		recorded=$$(cat "$$applied" 2>/dev/null || true); \
		certs="$${IBEX_V1_CERTS_DIR:-infra/compose/v1-single-node/certs}"; \
		if [ -f "$$certs/.certificates-changed" ]; then \
			echo 'certificate material changed; restarting the profile'; \
			"$(BASH)" "$(DEV_TOOL)" v1 down; \
			rm -f "$$certs/.certificates-changed"; \
		fi; \
		if [ "$${IBEX_V1_SKIP_BUILD:-0}" = "1" ]; then \
			echo 'IBEX_V1_SKIP_BUILD=1: reusing existing images (no build)'; \
		else \
			"$(BASH)" "$(DEV_TOOL)" v1 build; \
		fi; \
		active=$$(sha256sum "$$redis_conf" | awk '{print $$1}'); \
		pending="$$applied.pending.$$PPID"; \
		find "$$(dirname "$$applied")" -maxdepth 1 -name '.redis-conf-applied.pending.*' -mtime +0 -delete 2>/dev/null || true; \
		( umask 077; printf '%s\n' "$$active" > "$$pending" ); \
		recreate=0; \
		if [ -n "$$active" ] && [ -n "$$recorded" ] && [ "$$active" != "$$recorded" ]; then \
			recreate=1; \
		elif [ -n "$$active" ] && [ -z "$$recorded" ] \
			&& "$(BASH)" "$(DEV_TOOL)" v1 ps -q redis 2>/dev/null | grep -q .; then \
			echo 'redis is running without an applied digest; recreating redis'; \
			recreate=1; \
		fi; \
		if [ "$$recreate" = 1 ]; then \
			echo 'redis configuration changed; recreating redis'; \
			"$(BASH)" "$(DEV_TOOL)" v1 up --no-build -d --force-recreate redis; \
		fi
	@"$(BASH)" "$(DEV_TOOL)" v1 up -d
	@"$(BASH)" "$(DEV_TOOL)" v1 wait
	@# Arm WAL archiving. Idempotent, and soft on purpose: a repository outage
	@# must not stop the profile from serving. A failed arm is printed as a
	@# warning; `make v1-backup-init` is the strict check.
	@"$(BASH)" "$(DEV_TOOL)" v1 backup-init --soft
	@"$(BASH)" "$(DEV_TOOL)" v1 url
	@# O06: the URL check only proves the edge answers a static string. Follow it
	@# with an authenticated request. `v1 smoke` exits 4 when it skipped because
	@# the one-time PAT was already consumed; that single code is mapped here to a
	@# printed warning so a re-run of the start stays usable. Every other failure
	@# (1 = the profile was probed and failed) propagates. make v1-smoke runs the
	@# same check strictly and fails on 4, so a skip is never a silent pass.
	@rc=0; "$(BASH)" "$(DEV_TOOL)" v1 smoke --from-up || rc=$$?; \
	 if [ "$$rc" = 4 ]; then \
	   echo 'WARNING: authenticated v1 liveness is UNPROVEN on this run (smoke skipped: no readable bootstrap PAT). Restore the PAT and run make v1-smoke to prove it.'; \
	   exit 0; \
	 fi; \
	 exit $$rc
	@# Promote the captured digest only when redis.conf is byte-identical after
	@# startup. If it changed, the loaded configuration is unknown, so the marker
	@# is removed and the next start recreates redis. Temp+rename replaces a 0444
	@# marker; the state file stays 0600. The snapshot is per invocation (PPID), so
	@# overlapping starts cannot remove each other's file.
	@set -e; \
		env_file="$${IBEX_V1_ENV_FILE:-infra/compose/v1-single-node/.env}"; \
		applied="$$(dirname "$$env_file")/.redis-conf-applied"; \
		pending="$$applied.pending.$$PPID"; \
		redis_conf="$${IBEX_V1_SECRETS_DIR:-infra/compose/v1-single-node/secrets}/redis.conf"; \
		if [ ! -s "$$pending" ]; then echo 'the pre-start redis.conf digest is missing; refusing to record one' >&2; exit 1; fi; \
		pre=$$(cat "$$pending"); \
		post=$$(sha256sum "$$redis_conf" 2>/dev/null | awk '{print $$1}'); \
		if [ -z "$$pre" ] || [ "$$pre" != "$$post" ]; then \
			echo 'redis.conf changed while the profile was starting; the loaded configuration is unknown, so the next start recreates redis'; \
			rm -f "$$applied" "$$pending"; \
			exit 0; \
		fi; \
		tmp="$$(mktemp "$$(dirname "$$applied")/.redis-conf-applied.XXXXXX")"; \
		trap 'rm -f "$$tmp"' EXIT HUP INT TERM; \
		cp "$$pending" "$$tmp"; \
		chmod 0600 "$$tmp"; \
		mv -f "$$tmp" "$$applied"; \
		rm -f "$$pending"

v1-bootstrap-pat: ## Print the one-time bootstrap PAT from the host bind mount
	@"$(BASH)" "$(DEV_TOOL)" v1 bootstrap-pat

v1-down: ## Stop the v1-single-node profile (volumes are preserved)
	@"$(BASH)" "$(DEV_TOOL)" v1 down

v1-migrate: ## Run the one-shot v1-single-node Postgres migration service
	@"$(BASH)" "$(DEV_TOOL)" v1 migrate

v1-provision: ## Re-run the v1-single-node capability-login provisioning one-shot
	@# Repair path: migrate is idempotent and provision rewrites every verifier, so
	@# this recovers a profile whose credential write failed without a teardown.
	@"$(BASH)" "$(DEV_TOOL)" v1 provision

v1-logs: ## Tail v1-single-node logs (SERVICE=<name> for one service)
	@"$(BASH)" "$(DEV_TOOL)" v1 logs $(if $(SERVICE),$(SERVICE),)

v1-ps: ## Show v1-single-node service status
	@"$(BASH)" "$(DEV_TOOL)" v1 ps

v1-smoke: ## Prove the v1 profile with an authenticated edge request (O06)
	@"$(BASH)" "$(DEV_TOOL)" v1 smoke

v1-backup: ## Back up the v1-single-node Postgres with pgBackRest (TYPE=full|diff|incr|check)
	@"$(BASH)" "$(DEV_TOOL)" v1 backup "$(if $(TYPE),$(TYPE),full)"

v1-backup-init: ## Create/verify the pgBackRest stanza and repository (idempotent, strict)
	@"$(BASH)" "$(DEV_TOOL)" v1 backup-init

v1-restore: ## Restore the latest pgBackRest backup into the v1-single-node profile
	@"$(BASH)" "$(DEV_TOOL)" v1 restore

v1-pitr: ## Restore to a timestamp (TARGET=<ISO8601>; SCRATCH_VOLUME=<name> restores beside the live cluster; PITR_REPORT=<path>)
	@IBEX_PITR_SCRATCH_VOLUME="$(SCRATCH_VOLUME)" IBEX_PITR_REPORT="$(PITR_REPORT)" "$(BASH)" "$(DEV_TOOL)" v1 pitr "$(TARGET)"

v1-journey: ## Run the integrated write->search->chat->console journey (isolated project ibex-b2-journey)
	@"$(BASH)" infra/scripts/v1-b2-journey.sh

observability-up: ## Start local LGTM observability stack (Prometheus/Grafana/Tempo/Loki)
	@"$(BASH)" infra/scripts/observability-up.sh

observability-down: ## Stop local LGTM observability stack
	@"$(BASH)" infra/scripts/observability-down.sh

observability-smoke: ## Smoke-check Grafana/Prometheus/Tempo/Loki (+ optional ibex_* series)
	@"$(BASH)" infra/scripts/observability-smoke.sh

observability-traffic: ## Hit local /health+/metrics so Prometheus has ibex_* series
	@"$(BASH)" infra/scripts/observability-traffic.sh

observability-live-verify: ## Start services, generate traffic, assert Grafana/Prometheus series
	@"$(BASH)" infra/scripts/observability-live-verify.sh

alert-delivery-test: ## Prove alerts reach a real webhook receiver (Prometheus + Alertmanager + local sink)
	@"$(BASH)" infra/scripts/alert-delivery-test.sh

db-migrate: ## Apply all pending Postgres migrations
	@"$(BASH)" "$(DEV_TOOL)" db-migrate

db-migrate-down: ## Roll back one Postgres migration step
	@"$(BASH)" "$(DEV_TOOL)" db-migrate-down

db-version: ## Show current Postgres migration version
	@"$(BASH)" "$(DEV_TOOL)" db-version

db-seed: ## Seed local dev database with test org, user, agent, and PAT
	@"$(BASH)" "$(DEV_TOOL)" db-seed

db-repair-token-fks: ## Fix orphaned token FKs after failed migration 008/012
	@"$(BASH)" "$(DEV_TOOL)" db-repair-token-fks

clickhouse-migrate: ## Apply all pending ClickHouse migrations
	@"$(BASH)" "$(DEV_TOOL)" clickhouse-migrate

clickhouse-migrate-down: ## Roll back one ClickHouse migration step
	@"$(BASH)" "$(DEV_TOOL)" clickhouse-migrate-down

clickhouse-version: ## Show current ClickHouse migration version
	@"$(BASH)" "$(DEV_TOOL)" clickhouse-version

dev-smoke: ## Run local end-to-end smoke test (auth+proxy)
	@"$(BASH)" "$(DEV_TOOL)" dev-smoke

dev-smoke-live: ## Run live OpenRouter smoke test (auth+proxy+upstream)
	@"$(BASH)" "$(DEV_TOOL)" dev-smoke-live

e2e-wave2b-token-fks: ## Compose-dev Wave 2b token composite FK + CreateToken E2E
	@"$(BASH)" "$(DEV_TOOL)" e2e-wave2b-token-fks

verify-phase15: ## Verify unified public site (IBEX_SITE_URL, default production)
	@"$(BASH)" "$(DEV_TOOL)" verify-phase15

verify-phase25: ## Phase 2.5 exit gate verification (packages + Python services + optional e2e)
	@"$(BASH)" infra/scripts/verify_phase25.sh

e2e-phase25: ## Multi-service e2e (auth+proxy+embedder+mcp) against local processes
	@"$(BASH)" infra/scripts/e2e_phase25.sh

e2e-smoke-p3-memory: ## Phase 3 memory HTTP lifecycle e2e (compose-test stack)
	@"$(BASH)" infra/scripts/verify_phase3_memory_e2e.sh

e2e-smoke-p3.5: ## Phase 3.5 learning-loop e2e (process-manage on compose-test infra)
	@"$(BASH)" infra/scripts/e2e_phase35.sh

mcp-conformance: ## MCP stub HTTP protocol checks (G6.M1 / exit criterion 7 evidence)
	@"$(BASH)" infra/scripts/mcp-conformance.sh

worker-dev: ## Run Celery worker locally (all queues; needs Redis)
	@cd services/worker && .venv/bin/celery -A app.celery_app:celery_app worker \
		-n ibex-worker@%h \
		-Q extraction,embedding,maintenance,mcp_audit --loglevel=info

worker-beat-dev: ## Run Celery beat locally (scheduled maintenance and billing sweeps; needs Redis)
	@mkdir -p services/worker/.local/celerybeat
	@cd services/worker && .venv/bin/celery -A app.celery_app:celery_app beat \
		--loglevel=info --schedule=.local/celerybeat/celerybeat-schedule

worker-ping: ## Celery inspect ping against local worker broker
	@cd services/worker && .venv/bin/celery -A app.celery_app:celery_app inspect ping --timeout=5
