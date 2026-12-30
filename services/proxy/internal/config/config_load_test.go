package config

import (
	"log/slog"
	"os"
	"strings"
	"testing"
	"time"
)

type loadCase struct {
	name    string
	env     map[string]string
	wantErr bool
	check   func(t *testing.T, cfg Config)
}

func loadCases() []loadCase {
	cases := baseLoadCases()
	cases = append(cases, idempotencyLeaseLoadCases()...)
	return append(cases, contextFlagLoadCases()...)
}

func baseLoadCases() []loadCase {
	return []loadCase{
		{
			name: "happy path",
			env: map[string]string{
				"IBEX_ENV": "development", "IBEX_LOG_LEVEL": "WARN",
				"IBEX_RATE_LIMIT_DEFAULT_RPM":   "500",
				"IBEX_RATE_LIMIT_GLOBAL_RPM":    "250000",
				"IBEX_RATE_LIMIT_ORG_OVERRIDES": "550e8400-e29b-41d4-a716-446655440000=1000",
				"REDIS_URL":                     "redis://127.0.0.1:6379/0",
			},
			check: checkHappyPathLoad,
		},
		{
			name: "explicit empty context grpc target skips dial default",
			env: map[string]string{
				"IBEX_ENV":                 "development",
				"IBEX_CONTEXT_GRPC_TARGET": "",
			},
			check: checkEmptyContextTargetDefaults,
		},
		{
			name:    "invalid log level",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_LOG_LEVEL": "VERBOSE"},
			wantErr: true,
		},
		{
			name: "invalid org rpm overrides",
			env: map[string]string{
				"IBEX_ENV": "development", "IBEX_RATE_LIMIT_ORG_OVERRIDES": "not-a-uuid=60",
			},
			wantErr: true,
		},
		{
			name:    "zero shutdown timeout",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_SHUTDOWN_TIMEOUT": "0s"},
			wantErr: true,
		},
		{
			name:    "invalid self-hosted enabled flag",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_SELFHOSTED_ENABLED": "maybe"},
			wantErr: true,
		},
		{
			name:    "invalid capability overlays",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_MODEL_CAPABILITY_OVERLAYS": "{"},
			wantErr: true,
		},
	}
}

func idempotencyLeaseLoadCases() []loadCase {
	return []loadCase{
		{
			name: "idempotency ledger lease default",
			env:  map[string]string{"IBEX_ENV": "development"},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.IdempotencyLedgerLease != defaultIdempotencyLedgerLease {
					t.Fatalf("IdempotencyLedgerLease = %s, want %s", cfg.IdempotencyLedgerLease, defaultIdempotencyLedgerLease)
				}
			},
		},
		{
			name: "idempotency ledger lease custom",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "45s",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.IdempotencyLedgerLease != 45*time.Second {
					t.Fatalf("IdempotencyLedgerLease = %s, want 45s", cfg.IdempotencyLedgerLease)
				}
			},
		},
		{
			name: "idempotency ledger lease minimum 3s",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "3s",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.IdempotencyLedgerLease != 3*time.Second {
					t.Fatalf("IdempotencyLedgerLease = %s, want 3s", cfg.IdempotencyLedgerLease)
				}
			},
		},
		{
			name: "idempotency ledger lease zero rejected",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "0s",
			},
			wantErr: true,
		},
		{
			name: "idempotency ledger lease negative rejected",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "-1s",
			},
			wantErr: true,
		},
		{
			name: "idempotency ledger lease 2s below minimum rejected",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "2s",
			},
			wantErr: true,
		},
		{
			name: "idempotency ledger lease 150ms below minimum rejected",
			env: map[string]string{
				"IBEX_ENV":                            "development",
				"IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE": "150ms",
			},
			wantErr: true,
		},
	}
}

func contextFlagLoadCases() []loadCase {
	cases := contextEnabledLoadCases()
	cases = append(cases, contextColocatedLoadCases()...)
	return append(cases, contextEmbedMetadataLoadCases()...)
}

func contextEnabledLoadCases() []loadCase {
	return []loadCase{
		{
			name: "context enabled true",
			env: map[string]string{
				"IBEX_ENV":                        "development",
				"IBEX_CONTEXT_ENABLED":            "true",
				"IBEX_CONTEXT_GRPC_SERVICE_TOKEN": testContextServiceToken,
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if !cfg.ContextEnabled {
					t.Fatal("ContextEnabled = false, want true")
				}
				if cfg.ContextGRPCServiceToken != testContextServiceToken {
					t.Fatal("ContextGRPCServiceToken was not loaded from IBEX_CONTEXT_GRPC_SERVICE_TOKEN")
				}
			},
		},
		{
			name:    "context enabled without service token",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_CONTEXT_ENABLED": "true"},
			wantErr: true,
		},
		{
			name: "context enabled outside development and test",
			env: map[string]string{
				"IBEX_ENV":                        "staging",
				"REDIS_URL":                       "redis://127.0.0.1:6379/0",
				"IBEX_CONTEXT_ENABLED":            "true",
				"IBEX_CONTEXT_GRPC_SERVICE_TOKEN": testContextServiceToken,
			},
			wantErr: true,
		},
		{
			name: "context disabled needs no service token",
			env: map[string]string{
				"IBEX_ENV":             "development",
				"IBEX_CONTEXT_ENABLED": "false",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.ContextEnabled {
					t.Fatal("ContextEnabled = true, want false")
				}
				if cfg.ContextGRPCServiceToken != "" {
					t.Fatal("ContextGRPCServiceToken must stay empty when unset")
				}
			},
		},
		{
			name:    "invalid context enabled",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_CONTEXT_ENABLED": "maybe"},
			wantErr: true,
		},
	}
}

func contextColocatedLoadCases() []loadCase {
	return []loadCase{
		{
			name: "context colocated true",
			env: map[string]string{
				"IBEX_ENV":               "development",
				"IBEX_CONTEXT_COLOCATED": "true",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if !cfg.ContextColocated {
					t.Fatal("ContextColocated = false, want true")
				}
			},
		},
		{
			name: "context colocated false",
			env: map[string]string{
				"IBEX_ENV":               "development",
				"IBEX_CONTEXT_COLOCATED": "false",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.ContextColocated {
					t.Fatal("ContextColocated = true, want false")
				}
			},
		},
		{
			name:    "invalid context colocated",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_CONTEXT_COLOCATED": "maybe"},
			wantErr: true,
		},
	}
}

func contextEmbedMetadataLoadCases() []loadCase {
	return []loadCase{
		{
			name: "context embed metadata true",
			env: map[string]string{
				"IBEX_ENV":                    "development",
				"IBEX_CONTEXT_EMBED_METADATA": "true",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if !cfg.ContextEmbedMetadata {
					t.Fatal("ContextEmbedMetadata = false, want true")
				}
			},
		},
		{
			name:    "invalid context embed metadata",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_CONTEXT_EMBED_METADATA": "maybe"},
			wantErr: true,
		},
	}
}

func checkHappyPathLoad(t *testing.T, cfg Config) {
	t.Helper()
	if cfg.LogLevel != slog.LevelWarn {
		t.Fatalf("log level: %v", cfg.LogLevel)
	}
	if cfg.RateLimit.DefaultRPM != 500 || len(cfg.RateLimit.OrgOverrides) != 1 {
		t.Fatalf("rate limit: %+v", cfg.RateLimit)
	}
	if cfg.RateLimit.GlobalRPM != 250000 {
		t.Fatalf("GlobalRPM=%d want 250000", cfg.RateLimit.GlobalRPM)
	}
	if cfg.ContextGRPCTarget != defaultContextGRPCTarget {
		t.Fatalf("ContextGRPCTarget = %q, want default %q", cfg.ContextGRPCTarget, defaultContextGRPCTarget)
	}
}

func checkEmptyContextTargetDefaults(t *testing.T, cfg Config) {
	t.Helper()
	if cfg.ContextGRPCTarget != "" {
		t.Fatalf("ContextGRPCTarget = %q, want empty so dial is skipped", cfg.ContextGRPCTarget)
	}
	if cfg.ContextAssembleTimeout != defaultContextAssembleTimeout {
		t.Fatalf("ContextAssembleTimeout = %s, want %s", cfg.ContextAssembleTimeout, defaultContextAssembleTimeout)
	}
	if cfg.ContextEnabled {
		t.Fatal("ContextEnabled default must be false")
	}
	if cfg.ContextEmbedMetadata {
		t.Fatal("ContextEmbedMetadata default must be false")
	}
}

func runLoadCase(t *testing.T, tc loadCase) {
	t.Helper()
	withProxyEnv(t, tc.env)
	cfg, err := Load()
	if tc.wantErr {
		if err == nil {
			t.Fatal("expected error")
		}
		return
	}
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if tc.check != nil {
		tc.check(t, cfg)
	}
}

func TestLoad(t *testing.T) {
	for _, tc := range loadCases() {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			runLoadCase(t, tc)
		})
	}
}

func TestLoad_RejectsRemovedModelPolicyPassthrough(t *testing.T) {
	t.Setenv("IBEX_ENV", "development")
	t.Setenv("IBEX_MODEL_POLICY_ALLOW_PASSTHROUGH", "true")
	_, err := Load()
	if err == nil || !strings.Contains(err.Error(), "has been removed") {
		t.Fatalf("Load() error=%v, want removed fail-open setting error", err)
	}
}

func TestLoad_PolicyRevokedKeyIDs(t *testing.T) {
	cases := []struct {
		name      string
		raw       string
		withKeys  bool
		wantCount int
		wantCSV   string
	}{
		{
			name:      "trims deduplicates and ignores blank fields",
			raw:       " v1 , v2,v1, ",
			withKeys:  true,
			wantCount: 2,
			wantCSV:   "v1,v2",
		},
		{
			name:      "blank-only fields ignored without policy keys",
			raw:       " , , ",
			wantCount: 0,
			wantCSV:   "",
		},
	}
	for _, tc := range cases {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			env := map[string]string{
				"IBEX_ENV":                          "development",
				"IBEX_PROXY_POLICY_REVOKED_KEY_IDS": tc.raw,
			}
			if tc.withKeys {
				env["IBEX_PROXY_POLICY_PUBLIC_KEYS"] = proxyPolicyKeysJSON(t)
			}
			withProxyEnv(t, env)
			cfg, err := Load()
			if err != nil {
				t.Fatalf("Load: %v", err)
			}
			if len(cfg.PolicyRevokedKeyIDs) != tc.wantCount {
				t.Fatalf("PolicyRevokedKeyIDs = %v, want %d entries", cfg.PolicyRevokedKeyIDs, tc.wantCount)
			}
			if strings.Join(cfg.PolicyRevokedKeyIDs, ",") != tc.wantCSV {
				t.Fatalf("PolicyRevokedKeyIDs = %v, want CSV %q", cfg.PolicyRevokedKeyIDs, tc.wantCSV)
			}
		})
	}
}

func TestLoad_PolicyRevokedKeyIDsWithoutPolicyKeysRejected(t *testing.T) {
	withProxyEnv(t, map[string]string{
		"IBEX_ENV":                          "development",
		"IBEX_PROXY_POLICY_REVOKED_KEY_IDS": "v1",
	})
	_, err := Load()
	if err == nil {
		t.Fatal("expected Load to reject revoked ids without policy keys")
	}
	if !strings.Contains(err.Error(), "IBEX_PROXY_POLICY_REVOKED_KEY_IDS") {
		t.Fatalf("Load() error=%v, want IBEX_PROXY_POLICY_REVOKED_KEY_IDS", err)
	}
	if !strings.Contains(err.Error(), "IBEX_PROXY_POLICY_PUBLIC_KEYS") {
		t.Fatalf("Load() error=%v, want IBEX_PROXY_POLICY_PUBLIC_KEYS", err)
	}
}

func TestLoad_RejectsInvalidContextColocated(t *testing.T) {
	t.Setenv("IBEX_ENV", "development")
	t.Setenv("IBEX_CONTEXT_COLOCATED", "maybe")
	_, err := Load()
	if err == nil || !strings.Contains(err.Error(), "IBEX_CONTEXT_COLOCATED") {
		t.Fatalf("Load() error=%v, want error naming IBEX_CONTEXT_COLOCATED", err)
	}
}

func TestLoad_RequiresExplicitEnvironment(t *testing.T) {
	t.Setenv("IBEX_ENV", "")
	for _, state := range []string{"empty", "unset"} {
		t.Run(state, func(t *testing.T) {
			if state == "unset" {
				if err := os.Unsetenv("IBEX_ENV"); err != nil {
					t.Fatalf("Unsetenv: %v", err)
				}
			}
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), "IBEX_ENV must be set explicitly") {
				t.Fatalf("Load() error=%v, want explicit environment error", err)
			}
		})
	}
}

func TestLoad_ToolEgress(t *testing.T) {
	cases := []loadCase{
		{
			name: "defaults to off",
			env:  map[string]string{"IBEX_ENV": "development"},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.ToolEgress != "off" || len(cfg.ToolAllowlist) != 0 {
					t.Fatalf("ToolEgress=%q allowlist=%v, want off and empty", cfg.ToolEgress, cfg.ToolAllowlist)
				}
			},
		},
		{
			name: "allowlist parses and trims names",
			env: map[string]string{
				"IBEX_ENV":            "development",
				"IBEX_TOOL_EGRESS":    "allowlist",
				"IBEX_TOOL_ALLOWLIST": " weather , search ,, ",
			},
			check: func(t *testing.T, cfg Config) {
				t.Helper()
				if cfg.ToolEgress != "allowlist" {
					t.Fatalf("ToolEgress=%q", cfg.ToolEgress)
				}
				if len(cfg.ToolAllowlist) != 2 {
					t.Fatalf("ToolAllowlist=%v, want two entries", cfg.ToolAllowlist)
				}
				if cfg.ToolAllowlist[0] != "weather" || cfg.ToolAllowlist[1] != "search" {
					t.Fatalf("ToolAllowlist=%v, want [weather search]", cfg.ToolAllowlist)
				}
			},
		},
		{
			name:    "allowlist without names is a configuration error",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_TOOL_EGRESS": "allowlist"},
			wantErr: true,
		},
		{
			name:    "unknown mode is rejected",
			env:     map[string]string{"IBEX_ENV": "development", "IBEX_TOOL_EGRESS": "block-everything"},
			wantErr: true,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) { runLoadCase(t, tc) })
	}
}
