package config

import (
	"fmt"
	"log/slog"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

const (
	validOrgIDEnv   = "11111111-1111-4111-8111-111111111111"
	validAgentIDEnv = "22222222-2222-4222-8222-222222222222"
)

func setBaseEnv(t *testing.T) {
	t.Helper()
	t.Setenv("IBEX_ENV", "development")
	t.Setenv("IBEX_RELAY_ENABLED", "false")
}

func setValidAllowlistEnv(t *testing.T) {
	t.Helper()
	t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", validOrgIDEnv)
	t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", validAgentIDEnv)
}

func allowlistEnvValue(n int) string {
	ids := make([]string, n)
	for i := range ids {
		ids[i] = fmt.Sprintf("00000000-0000-4000-8000-%012d", i+1)
	}
	return strings.Join(ids, ",")
}

// requireLoadError asserts that Load fails with an error naming wantEnv and,
// when wantSub is non-empty, containing that substring.
func requireLoadError(t *testing.T, wantEnv, wantSub string) {
	t.Helper()
	_, err := Load()
	if err == nil {
		t.Fatalf("want %s error, got nil", wantEnv)
	}
	if !strings.Contains(err.Error(), wantEnv) {
		t.Fatalf("error %q must name %s", err, wantEnv)
	}
	if wantSub == "" {
		return
	}
	if !strings.Contains(err.Error(), wantSub) {
		t.Fatalf("error %q must contain %q", err, wantSub)
	}
}

func TestLoad_DisabledByDefault(t *testing.T) {
	setBaseEnv(t)
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.Enabled {
		t.Fatal("relay must be disabled by default")
	}
	if cfg.Port != "8081" {
		t.Fatalf("port: got %q want 8081", cfg.Port)
	}
	if cfg.BatchSize != defaultBatchSize || cfg.MaxAttempts != defaultMaxAttempts {
		t.Fatalf("defaults: %+v", cfg)
	}
	if cfg.PollInterval != defaultPollInterval || cfg.RecoverAfter != defaultRecoverAfter {
		t.Fatalf("duration defaults: %+v", cfg)
	}
}

func TestLoad_RequiresExplicitEnvironment(t *testing.T) {
	t.Setenv("IBEX_RELAY_ENABLED", "false")
	t.Setenv("IBEX_ENV", "")
	if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_ENV") {
		t.Fatalf("want IBEX_ENV error, got %v", err)
	}
}

func TestLoad_RejectsUnknownEnvironment(t *testing.T) {
	t.Setenv("IBEX_RELAY_ENABLED", "false")
	for _, raw := range []string{"prod", "test", "Production"} {
		t.Run(raw, func(t *testing.T) {
			t.Setenv("IBEX_ENV", raw)
			if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_ENV") {
				t.Fatalf("env %q must be rejected, got %v", raw, err)
			}
		})
	}
}

func TestLoad_EnabledRequiresPostgresDSN(t *testing.T) {
	setBaseEnv(t)
	setValidAllowlistEnv(t)
	t.Setenv("IBEX_RELAY_ENABLED", "true")
	t.Setenv("IBEX_RELAY_POSTGRES_DSN", "")
	t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "clickhouse://ibex:ibex@ch:9000/ibex")
	if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_RELAY_POSTGRES_DSN") {
		t.Fatalf("want postgres DSN error, got %v", err)
	}
}

func TestLoad_EnabledRequiresClickHouseDSN(t *testing.T) {
	setBaseEnv(t)
	setValidAllowlistEnv(t)
	t.Setenv("IBEX_RELAY_ENABLED", "true")
	t.Setenv("IBEX_RELAY_POSTGRES_DSN", "postgres://relay:pw@db:5432/ibex?sslmode=disable")
	t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "")
	if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_RELAY_CLICKHOUSE_DSN") {
		t.Fatalf("want clickhouse DSN error, got %v", err)
	}
}

func TestLoad_EnabledWithBothDSNs(t *testing.T) {
	setBaseEnv(t)
	setValidAllowlistEnv(t)
	t.Setenv("IBEX_RELAY_ENABLED", "true")
	t.Setenv("IBEX_RELAY_POSTGRES_DSN", "postgres://relay:pw@db:5432/ibex?sslmode=disable")
	t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "clickhouse://ibex:ibex@ch:9000/ibex")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if !cfg.Enabled {
		t.Fatal("relay must be enabled")
	}
	if cfg.PostgresDSN.String() == "" || cfg.ClickHouseDSN.String() == "" {
		t.Fatalf("enabled config: %+v", cfg)
	}
}

func TestLoad_EnabledFlagVariants(t *testing.T) {
	setBaseEnv(t)
	setValidAllowlistEnv(t)
	t.Setenv("IBEX_RELAY_POSTGRES_DSN", "postgres://relay:pw@db:5432/ibex?sslmode=disable")
	t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "clickhouse://ibex:ibex@ch:9000/ibex")
	for _, raw := range []string{"1", "true", "TRUE", "yes", "on"} {
		t.Setenv("IBEX_RELAY_ENABLED", raw)
		cfg, err := Load()
		if err != nil {
			t.Fatalf("load %q: %v", raw, err)
		}
		if !cfg.Enabled {
			t.Fatalf("value %q must enable the relay", raw)
		}
	}
	t.Setenv("IBEX_RELAY_ENABLED", "sometimes")
	if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_RELAY_ENABLED") {
		t.Fatalf("want enabled flag error, got %v", err)
	}
}

func TestLoad_Bounds(t *testing.T) {
	cases := []struct {
		name string
		env  string
		val  string
		want string
	}{
		{"poll_too_small", "IBEX_RELAY_POLL_INTERVAL", "100ms", "IBEX_RELAY_POLL_INTERVAL"},
		{"poll_too_large", "IBEX_RELAY_POLL_INTERVAL", "10m", "IBEX_RELAY_POLL_INTERVAL"},
		{"batch_too_large", "IBEX_RELAY_BATCH_SIZE", "257", "IBEX_RELAY_BATCH_SIZE"},
		{"batch_negative", "IBEX_RELAY_BATCH_SIZE", "-1", "IBEX_RELAY_BATCH_SIZE"},
		{"attempts_zero_is_default_but_negative_fails", "IBEX_RELAY_MAX_ATTEMPTS", "-2", "IBEX_RELAY_MAX_ATTEMPTS"},
		{"attempts_too_large", "IBEX_RELAY_MAX_ATTEMPTS", "101", "IBEX_RELAY_MAX_ATTEMPTS"},
		{"recover_too_small", "IBEX_RELAY_RECOVER_AFTER", "100ms", "IBEX_RELAY_RECOVER_AFTER"},
		{"recover_too_large", "IBEX_RELAY_RECOVER_AFTER", "2h", "IBEX_RELAY_RECOVER_AFTER"},
		{"operation_too_small", "IBEX_RELAY_OPERATION_TIMEOUT", "100ms", "IBEX_RELAY_OPERATION_TIMEOUT"},
		{"operation_too_large", "IBEX_RELAY_OPERATION_TIMEOUT", "10m", "IBEX_RELAY_OPERATION_TIMEOUT"},
		{"backoff_too_small", "IBEX_RELAY_ERROR_BACKOFF", "100ms", "IBEX_RELAY_ERROR_BACKOFF"},
		{"backoff_too_large", "IBEX_RELAY_ERROR_BACKOFF", "2m", "IBEX_RELAY_ERROR_BACKOFF"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv(tc.env, tc.val)
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("env %s=%s: want %q error, got %v", tc.env, tc.val, tc.want, err)
			}
		})
	}
}

func TestLoad_BoundaryValuesAccepted(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_RELAY_POLL_INTERVAL", minPollInterval.String())
	t.Setenv("IBEX_RELAY_BATCH_SIZE", "256")
	t.Setenv("IBEX_RELAY_MAX_ATTEMPTS", "100")
	t.Setenv("IBEX_RELAY_RECOVER_AFTER", maxRecoverAfter.String())
	t.Setenv("IBEX_RELAY_OPERATION_TIMEOUT", maxOperationTimeout.String())
	t.Setenv("IBEX_RELAY_ERROR_BACKOFF", minErrorBackoff.String())
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.BatchSize != 256 || cfg.MaxAttempts != 100 {
		t.Fatalf("bounds: %+v", cfg)
	}
}

func TestLoad_ShutdownTimeout(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_SHUTDOWN_TIMEOUT", "45s")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.ShutdownTimeout != 45*time.Second {
		t.Fatalf("shutdown timeout: got %s", cfg.ShutdownTimeout)
	}
}

func TestLoad_LogLevelValidation(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_LOG_LEVEL", "chatty")
	if _, err := Load(); err == nil || !strings.Contains(err.Error(), "IBEX_LOG_LEVEL") {
		t.Fatalf("want log level error, got %v", err)
	}
}

func TestParseLogLevel(t *testing.T) {
	for raw, want := range map[string]slog.Level{
		"debug":   slog.LevelDebug,
		"INFO":    slog.LevelInfo,
		"Warn":    slog.LevelWarn,
		"warning": slog.LevelWarn,
		" error ": slog.LevelError,
	} {
		got, err := parseLogLevel(raw)
		if err != nil || got != want {
			t.Fatalf("parseLogLevel(%q) = %v, %v; want %v", raw, got, err, want)
		}
	}
	if _, err := parseLogLevel("chatty"); err == nil {
		t.Fatal("invalid level must error")
	}
}

func TestRequireExplicitEnvironment_Unset(t *testing.T) {
	orig, had := os.LookupEnv("IBEX_ENV")
	if err := os.Unsetenv("IBEX_ENV"); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if had {
			_ = os.Setenv("IBEX_ENV", orig)
		}
	})
	if err := requireExplicitEnvironment(); err == nil {
		t.Fatal("unset IBEX_ENV must fail closed")
	}
}

func TestParseEnabledFlag_Invalid(t *testing.T) {
	if _, err := parseEnabledFlag("maybe", false); err == nil {
		t.Fatal("invalid enabled flag must fail")
	}
}

func TestLoad_InvalidEnabledFlag(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_RELAY_ENABLED", "maybe")
	if _, err := Load(); err == nil {
		t.Fatal("invalid IBEX_RELAY_ENABLED must fail")
	}
}

func TestParseEnabledFlag_EmptyUsesDefault(t *testing.T) {
	got, err := parseEnabledFlag("", true)
	if err != nil || !got {
		t.Fatalf("empty flag must use default, got value=%v err=%v", got, err)
	}
}

func TestLoad_InvalidShutdownTimeout(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_SHUTDOWN_TIMEOUT", "not-a-duration")
	if _, err := Load(); err == nil {
		t.Fatal("invalid IBEX_SHUTDOWN_TIMEOUT must fail")
	}
}

func TestLoad_DisabledDefaultsHaveEmptyAllowlist(t *testing.T) {
	setBaseEnv(t)
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.AllowedOrgIDs != nil || cfg.AllowedAgentIDs != nil {
		t.Fatalf("disabled defaults: org=%v agent=%v want nil", cfg.AllowedOrgIDs, cfg.AllowedAgentIDs)
	}
	t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", "   ")
	t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", "\t")
	cfg, err = Load()
	if err != nil {
		t.Fatalf("load whitespace-only: %v", err)
	}
	if cfg.AllowedOrgIDs != nil || cfg.AllowedAgentIDs != nil {
		t.Fatalf("whitespace-only raw: org=%v agent=%v want nil", cfg.AllowedOrgIDs, cfg.AllowedAgentIDs)
	}
}

func TestLoad_EnabledRequiresAllowlistLists(t *testing.T) {
	cases := []struct {
		name     string
		orgRaw   string
		agentRaw string
		wantEnv  string
	}{
		{"both missing", "", "", "IBEX_RELAY_ALLOWED_ORG_IDS"},
		{"org missing", "", validAgentIDEnv, "IBEX_RELAY_ALLOWED_ORG_IDS"},
		{"agent missing", validOrgIDEnv, "", "IBEX_RELAY_ALLOWED_AGENT_IDS"},
		{"whitespace agent missing", validOrgIDEnv, "   ", "IBEX_RELAY_ALLOWED_AGENT_IDS"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv("IBEX_RELAY_ENABLED", "true")
			t.Setenv("IBEX_RELAY_POSTGRES_DSN", "postgres://relay:pw@db:5432/ibex?sslmode=disable")
			t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "clickhouse://ibex:ibex@ch:9000/ibex")
			t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", tc.orgRaw)
			t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", tc.agentRaw)
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), tc.wantEnv) {
				t.Fatalf("want %s error, got %v", tc.wantEnv, err)
			}
		})
	}
}

func TestLoad_ValidAllowlistsParsed(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("IBEX_RELAY_ENABLED", "true")
	t.Setenv("IBEX_RELAY_POSTGRES_DSN", "postgres://relay:pw@db:5432/ibex?sslmode=disable")
	t.Setenv("IBEX_RELAY_CLICKHOUSE_DSN", "clickhouse://ibex:ibex@ch:9000/ibex")
	secondOrg := "00000000-0000-4000-8000-000000000002"
	secondAgent := "00000000-0000-4000-8000-000000000003"
	t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", "  "+validOrgIDEnv+" ,  "+secondOrg+"  ")
	t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", validAgentIDEnv+" , "+secondAgent+"  ")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	wantOrgs := []uuid.UUID{uuid.MustParse(validOrgIDEnv), uuid.MustParse(secondOrg)}
	if !slices.Equal(cfg.AllowedOrgIDs, wantOrgs) {
		t.Fatalf("org ids: got %v want %v", cfg.AllowedOrgIDs, wantOrgs)
	}
	wantAgents := []uuid.UUID{uuid.MustParse(validAgentIDEnv), uuid.MustParse(secondAgent)}
	if !slices.Equal(cfg.AllowedAgentIDs, wantAgents) {
		t.Fatalf("agent ids: got %v want %v", cfg.AllowedAgentIDs, wantAgents)
	}
}

func TestLoad_InvalidAllowlistFormats(t *testing.T) {
	cases := []struct {
		name    string
		raw     func() string
		wantSub string
	}{
		{"invalid uuid", func() string { return "not-a-uuid" }, "not a valid UUID"},
		{"uppercase uuid", func() string { return strings.ToUpper("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa") }, "canonical"},
		{"braced uuid", func() string { return "{" + validOrgIDEnv + "}" }, "canonical"},
		{"urn uuid", func() string { return "urn:uuid:" + validOrgIDEnv }, "canonical"},
		{"nil uuid", func() string { return uuid.Nil.String() }, "nil UUID"},
		{"double comma", func() string { return validOrgIDEnv + ",," + validAgentIDEnv }, "must not be empty"},
		{"trailing comma", func() string { return validOrgIDEnv + "," }, "must not be empty"},
		{"leading comma", func() string { return "," + validOrgIDEnv }, "must not be empty"},
		{"duplicate", func() string { return validOrgIDEnv + "," + validOrgIDEnv }, "duplicates"},
		{"too many entries", func() string { return allowlistEnvValue(257) }, "between 1 and 256"},
	}
	envNames := []string{"IBEX_RELAY_ALLOWED_ORG_IDS", "IBEX_RELAY_ALLOWED_AGENT_IDS"}
	for _, envName := range envNames {
		for _, tc := range cases {
			t.Run(envName+"/"+tc.name, func(t *testing.T) {
				setBaseEnv(t)
				if envName == "IBEX_RELAY_ALLOWED_ORG_IDS" {
					t.Setenv(envName, tc.raw())
					t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", validAgentIDEnv)
				} else {
					t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", validOrgIDEnv)
					t.Setenv(envName, tc.raw())
				}
				_, err := Load()
				if err == nil {
					t.Fatal("expected allowlist validation error")
				}
				if !strings.Contains(err.Error(), envName) || !strings.Contains(err.Error(), tc.wantSub) {
					t.Fatalf("error=%q want env %q and substring %q", err, envName, tc.wantSub)
				}
			})
		}
	}
}

func TestLoad_AllowlistBoundsValidatedWhenDisabled(t *testing.T) {
	oversized := allowlistEnvValue(257)
	cases := []struct {
		name     string
		orgRaw   string
		agentRaw string
		wantEnv  string
		wantSub  string
	}{
		{
			name: "oversized org list", orgRaw: oversized, agentRaw: validAgentIDEnv,
			wantEnv: "IBEX_RELAY_ALLOWED_ORG_IDS", wantSub: "between 1 and 256",
		},
		{
			name: "oversized agent list", orgRaw: validOrgIDEnv, agentRaw: oversized,
			wantEnv: "IBEX_RELAY_ALLOWED_AGENT_IDS", wantSub: "between 1 and 256",
		},
		{
			name: "malformed org id", orgRaw: "not-a-uuid", agentRaw: validAgentIDEnv,
			wantEnv: "IBEX_RELAY_ALLOWED_ORG_IDS",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", tc.orgRaw)
			t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", tc.agentRaw)
			requireLoadError(t, tc.wantEnv, tc.wantSub)
		})
	}

	t.Run("max size accepted while disabled", func(t *testing.T) {
		setBaseEnv(t)
		t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", allowlistEnvValue(256))
		t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", allowlistEnvValue(256))
		cfg, err := Load()
		if err != nil {
			t.Fatalf("disabled max-size allowlists: %v", err)
		}
		if len(cfg.AllowedOrgIDs) != 256 {
			t.Fatalf("disabled max-size org allowlist: got %d want 256", len(cfg.AllowedOrgIDs))
		}
		if len(cfg.AllowedAgentIDs) != 256 {
			t.Fatalf("disabled max-size agent allowlist: got %d want 256", len(cfg.AllowedAgentIDs))
		}
	})
}

func TestLoad_PartialAllowlistDisabledRejected(t *testing.T) {
	cases := []struct {
		name     string
		orgRaw   string
		agentRaw string
		wantEnv  string
	}{
		{"org only", validOrgIDEnv, "", "IBEX_RELAY_ALLOWED_AGENT_IDS"},
		{"agent only", "", validAgentIDEnv, "IBEX_RELAY_ALLOWED_ORG_IDS"},
		{"agent whitespace only", validOrgIDEnv, "   ", "IBEX_RELAY_ALLOWED_AGENT_IDS"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv("IBEX_RELAY_ALLOWED_ORG_IDS", tc.orgRaw)
			t.Setenv("IBEX_RELAY_ALLOWED_AGENT_IDS", tc.agentRaw)
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), tc.wantEnv) {
				t.Fatalf("want %s error, got %v", tc.wantEnv, err)
			}
		})
	}

	t.Run("both valid disabled accepted", func(t *testing.T) {
		setBaseEnv(t)
		setValidAllowlistEnv(t)
		cfg, err := Load()
		if err != nil {
			t.Fatalf("load: %v", err)
		}
		if len(cfg.AllowedOrgIDs) != 1 || len(cfg.AllowedAgentIDs) != 1 {
			t.Fatalf("allowlists: org=%v agent=%v", cfg.AllowedOrgIDs, cfg.AllowedAgentIDs)
		}
	})
}
