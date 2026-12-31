package config

import (
	"strings"
	"testing"
	"time"
)

func assertEvidenceModeLoad(t *testing.T, env map[string]string, wantMode string) {
	t.Helper()
	withProxyEnv(t, env)
	cfg, err := Load()
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if cfg.EvidenceMode != wantMode {
		t.Fatalf("EvidenceMode = %q, want %q", cfg.EvidenceMode, wantMode)
	}
	if cfg.EvidenceTimeout != defaultEvidenceTimeout {
		t.Fatalf("EvidenceTimeout = %s, want %s", cfg.EvidenceTimeout, defaultEvidenceTimeout)
	}
}

func TestLoad_EvidenceModeDefaults(t *testing.T) {
	assertEvidenceModeLoad(t, map[string]string{
		"IBEX_ENV":                 "development",
		"POSTGRES_DSN":             "",
		"IBEX_PROXY_EVIDENCE_MODE": "",
	}, EvidenceModePostResponse)
}

func TestLoad_EvidenceModeResponseBoundRequiresPostgresDSN(t *testing.T) {
	assertEvidenceModeLoad(t, map[string]string{
		"IBEX_ENV":                 "development",
		"IBEX_PROXY_EVIDENCE_MODE": "  RESPONSE_BOUND  ",
		"POSTGRES_DSN":             "postgres://user:pass@db:5432/ibex",
	}, EvidenceModeResponseBound)
}

func TestLoad_EvidenceModeResponseBoundWithoutPostgresDSNRejected(t *testing.T) {
	withProxyEnv(t, map[string]string{
		"IBEX_ENV":                 "development",
		"IBEX_PROXY_EVIDENCE_MODE": "response_bound",
		"POSTGRES_DSN":             "",
	})
	_, err := Load()
	if err == nil {
		t.Fatal("expected Load to reject response_bound without POSTGRES_DSN")
	}
	if !strings.Contains(err.Error(), "IBEX_PROXY_EVIDENCE_MODE") {
		t.Fatalf("Load() error=%v, want error naming IBEX_PROXY_EVIDENCE_MODE and POSTGRES_DSN", err)
	}
	if !strings.Contains(err.Error(), "POSTGRES_DSN") {
		t.Fatalf("Load() error=%v, want error naming IBEX_PROXY_EVIDENCE_MODE and POSTGRES_DSN", err)
	}
}

func TestLoad_EvidenceModeInvalidRejected(t *testing.T) {
	for _, raw := range []string{"allow_uncertified", "bogus"} {
		t.Run(raw, func(t *testing.T) {
			withProxyEnv(t, map[string]string{
				"IBEX_ENV":                 "development",
				"IBEX_PROXY_EVIDENCE_MODE": raw,
			})
			_, err := Load()
			if err == nil {
				t.Fatalf("expected Load to reject evidence mode %q", raw)
			}
			if !strings.Contains(err.Error(), "IBEX_PROXY_EVIDENCE_MODE") {
				t.Fatalf("Load() error=%v, want error naming IBEX_PROXY_EVIDENCE_MODE", err)
			}
		})
	}
}

func TestLoad_EvidenceTimeout(t *testing.T) {
	cases := []struct {
		name    string
		raw     string
		want    time.Duration
		wantErr bool
	}{
		{name: "default", raw: "", want: defaultEvidenceTimeout},
		{name: "custom", raw: "750ms", want: 750 * time.Millisecond},
		{name: "minimum accepted", raw: "100ms", want: minEvidenceTimeout},
		{name: "maximum accepted", raw: "30s", want: maxEvidenceTimeout},
		{name: "zero rejected", raw: "0s", wantErr: true},
		{name: "negative rejected", raw: "-1s", wantErr: true},
		{name: "below minimum rejected", raw: "99ms", wantErr: true},
		{name: "above maximum rejected", raw: "31s", wantErr: true},
		{name: "malformed rejected", raw: "not-a-duration", wantErr: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			withProxyEnv(t, map[string]string{
				"IBEX_ENV":                    "development",
				"IBEX_PROXY_EVIDENCE_TIMEOUT": tc.raw,
			})
			cfg, err := Load()
			if tc.wantErr {
				if err == nil {
					t.Fatalf("expected Load to reject evidence timeout %q", tc.raw)
				}
				if !strings.Contains(err.Error(), "IBEX_PROXY_EVIDENCE_TIMEOUT") {
					t.Fatalf("Load() error=%v, want error naming IBEX_PROXY_EVIDENCE_TIMEOUT", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("Load: %v", err)
			}
			if cfg.EvidenceTimeout != tc.want {
				t.Fatalf("EvidenceTimeout = %s, want %s", cfg.EvidenceTimeout, tc.want)
			}
		})
	}
}

func TestUnit_Config_ApplyDefaultsEvidence(t *testing.T) {
	t.Setenv("IBEX_PROXY_EVIDENCE_TIMEOUT", "")
	var partial Config
	partial.ApplyDefaults()
	if partial.EvidenceMode != EvidenceModePostResponse {
		t.Fatalf("EvidenceMode = %q, want %q", partial.EvidenceMode, EvidenceModePostResponse)
	}
	if partial.EvidenceTimeout != defaultEvidenceTimeout {
		t.Fatalf("EvidenceTimeout = %s, want %s", partial.EvidenceTimeout, defaultEvidenceTimeout)
	}

	explicit := Config{EvidenceMode: " RESPONSE_BOUND ", EvidenceTimeout: 5 * time.Second}
	explicit.ApplyDefaults()
	if explicit.EvidenceMode != EvidenceModeResponseBound {
		t.Fatalf("EvidenceMode = %q, want %q", explicit.EvidenceMode, EvidenceModeResponseBound)
	}
	if explicit.EvidenceTimeout != 5*time.Second {
		t.Fatalf("EvidenceTimeout = %s, want 5s", explicit.EvidenceTimeout)
	}
}

func TestUnit_Config_ApplyDefaultsEvidencePreservesExplicitZeroFromEnv(t *testing.T) {
	t.Setenv("IBEX_PROXY_EVIDENCE_TIMEOUT", "0s")
	var cfg Config
	cfg.ApplyDefaults()
	if cfg.EvidenceTimeout != 0 {
		t.Fatalf("EvidenceTimeout = %s, want 0 preserved for Validate", cfg.EvidenceTimeout)
	}
	err := cfg.validateEvidence()
	if err == nil {
		t.Fatal("validateEvidence() error=<nil> want timeout error naming IBEX_PROXY_EVIDENCE_TIMEOUT")
	}
	if !strings.Contains(err.Error(), "IBEX_PROXY_EVIDENCE_TIMEOUT") {
		t.Fatalf("validateEvidence() error=%v, want timeout error naming IBEX_PROXY_EVIDENCE_TIMEOUT", err)
	}
}

func TestValidate_RejectsInvalidEvidenceMode(t *testing.T) {
	t.Parallel()
	cfg := validProxyConfig()
	cfg.EvidenceMode = "invalid"
	err := cfg.Validate()
	if err == nil {
		t.Fatal("Validate() error=<nil> want invalid evidence mode error")
	}
	if !strings.Contains(err.Error(), "IBEX_PROXY_EVIDENCE_MODE") {
		t.Fatalf("Validate() error=%v, want error naming IBEX_PROXY_EVIDENCE_MODE", err)
	}
}
