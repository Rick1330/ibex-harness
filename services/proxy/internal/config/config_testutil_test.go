package config

import (
	"os"
	"testing"
)

// ambientProxyEnvVars are variables a developer shell or CI job may export that
// would otherwise leak into a case that does not set them. Clearing them keeps
// the "unset" cases honest: without this, an ambient
// IBEX_CONTEXT_GRPC_SERVICE_TOKEN makes TestLoad/context_disabled_needs_no_service_token
// fail and TestLoad/context_enabled_without_service_token pass for the wrong
// reason.
var ambientProxyEnvVars = []string{
	"IBEX_CONTEXT_GRPC_SERVICE_TOKEN",
	"IBEX_CONTEXT_COLOCATED",
	"IBEX_AUTH_GRPC_CA_FILE",
	"IBEX_PROXY_POLICY_PUBLIC_KEYS",
	"IBEX_PROXY_POLICY_PUBLIC_KEYS_FILE",
	"IBEX_PROXY_POLICY_REVOKED_KEY_IDS",
	"IBEX_WORKER_ENQUEUE_BASE_URL",
	"IBEX_WORKER_ENQUEUE_API_TOKEN",
	"IBEX_WORKER_ENQUEUE_CLAIM_KEY",
	"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE",
	"IBEX_PROXY_EVIDENCE_MODE",
	"IBEX_PROXY_EVIDENCE_TIMEOUT",
}

// TestMain clears ambient proxy variables before any test runs. Some defaults
// (notably IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE) intentionally consult the
// process environment, so a developer shell or CI job exporting a value must
// not leak into unit tests that construct partial Config literals.
func TestMain(m *testing.M) {
	for _, key := range ambientProxyEnvVars {
		_ = os.Unsetenv(key)
	}
	os.Exit(m.Run())
}

// withProxyEnv applies the case environment after clearing ambient variables.
// t.Setenv restores every value on cleanup and forbids t.Parallel, so callers
// must stay sequential (TestLoad is).
func withProxyEnv(t *testing.T, env map[string]string) {
	t.Helper()
	for _, key := range ambientProxyEnvVars {
		t.Setenv(key, "")
	}
	for k, v := range env {
		t.Setenv(k, v)
	}
}
