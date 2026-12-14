package config

import (
	"strings"
	"testing"
)

const (
	testWorkerEnqueueBaseURL  = "http://worker:8007"
	testWorkerEnqueueToken    = "bearer-secret-value-for-enqueue"
	testWorkerEnqueueClaimKey = "claim-secret-value-for-enqueue"
)

func withWorkerEnqueueLoadEnv(claimKey string) map[string]string {
	env := map[string]string{
		"IBEX_ENV":                      "development",
		"IBEX_WORKER_ENQUEUE_BASE_URL":  testWorkerEnqueueBaseURL,
		"IBEX_WORKER_ENQUEUE_API_TOKEN": testWorkerEnqueueToken,
	}
	if claimKey != "" {
		env["IBEX_WORKER_ENQUEUE_CLAIM_KEY"] = claimKey
	}
	return env
}

func requireWorkerEnqueueLoadError(t *testing.T, env map[string]string) string {
	t.Helper()
	withProxyEnv(t, env)
	_, err := Load()
	if err == nil {
		t.Fatal("Load() error=nil want error")
	}
	return err.Error()
}

func TestLoad_WorkerEnqueueClaimKeyLoads(t *testing.T) {
	withProxyEnv(t, withWorkerEnqueueLoadEnv(testWorkerEnqueueClaimKey))
	cfg, err := Load()
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if cfg.WorkerEnqueueBaseURL != testWorkerEnqueueBaseURL {
		t.Fatalf("WorkerEnqueueBaseURL=%q", cfg.WorkerEnqueueBaseURL)
	}
	if cfg.WorkerEnqueueAPIToken != testWorkerEnqueueToken {
		t.Fatal("WorkerEnqueueAPIToken was not loaded")
	}
	if cfg.WorkerEnqueueClaimKey != testWorkerEnqueueClaimKey {
		t.Fatal("WorkerEnqueueClaimKey was not loaded")
	}
}

func TestLoad_WorkerEnqueueClaimKeyMissingWhenEnabled(t *testing.T) {
	msg := requireWorkerEnqueueLoadError(t, withWorkerEnqueueLoadEnv(""))
	assertTextContainsAll(t, msg, "IBEX_WORKER_ENQUEUE_CLAIM_KEY")
	assertTextContainsNone(t, msg, testWorkerEnqueueToken, testWorkerEnqueueClaimKey)
}

func TestLoad_WorkerEnqueueClaimKeyEqualToToken(t *testing.T) {
	env := withWorkerEnqueueLoadEnv(testWorkerEnqueueToken)
	msg := requireWorkerEnqueueLoadError(t, env)
	assertTextContainsAll(t, msg, "IBEX_WORKER_ENQUEUE_CLAIM_KEY", "IBEX_WORKER_ENQUEUE_API_TOKEN")
	assertTextContainsNone(t, msg, testWorkerEnqueueToken)
}

func workerEnqueueValidationConfig(token, claimKey string) Config {
	cfg := validProxyConfig()
	cfg.WorkerEnqueueBaseURL = testWorkerEnqueueBaseURL
	cfg.WorkerEnqueueAPIToken = token
	cfg.WorkerEnqueueClaimKey = claimKey
	return cfg
}

func requireWorkerEnqueueValidationError(t *testing.T, cfg Config) string {
	t.Helper()
	err := cfg.Validate()
	if err == nil {
		t.Fatal("Validate() error=nil want error")
	}
	return err.Error()
}

func assertTextContainsAll(t *testing.T, text string, wanted ...string) {
	t.Helper()
	for _, want := range wanted {
		if !strings.Contains(text, want) {
			t.Fatalf("%q does not contain %q", text, want)
		}
	}
}

func assertTextContainsNone(t *testing.T, text string, forbidden ...string) {
	t.Helper()
	for _, value := range forbidden {
		if strings.Contains(text, value) {
			t.Fatalf("%q leaked secret value", text)
		}
	}
}

func TestValidate_WorkerEnqueueClaimKeyValidDistinct(t *testing.T) {
	t.Parallel()
	cfg := workerEnqueueValidationConfig(testWorkerEnqueueToken, testWorkerEnqueueClaimKey)
	if err := cfg.Validate(); err != nil {
		t.Fatalf("Validate() error=%v want nil", err)
	}
}

func TestValidate_WorkerEnqueueClaimKeyMissing(t *testing.T) {
	t.Parallel()
	msg := requireWorkerEnqueueValidationError(
		t, workerEnqueueValidationConfig(testWorkerEnqueueToken, ""),
	)
	assertTextContainsAll(
		t, msg,
		"IBEX_WORKER_ENQUEUE_CLAIM_KEY",
		"IBEX_WORKER_ENQUEUE_API_TOKEN",
		"IBEX_WORKER_ENQUEUE_BASE_URL",
	)
	assertTextContainsNone(t, msg, testWorkerEnqueueToken, testWorkerEnqueueClaimKey)
}

func assertWorkerEnqueueEqualClaimKeyError(t *testing.T, msg string) {
	t.Helper()
	assertTextContainsAll(t, msg, "IBEX_WORKER_ENQUEUE_CLAIM_KEY", "IBEX_WORKER_ENQUEUE_API_TOKEN")
	assertTextContainsNone(t, msg, testWorkerEnqueueToken)
}

func TestValidate_WorkerEnqueueClaimKeyEqualToToken(t *testing.T) {
	t.Parallel()
	variants := []struct {
		name     string
		claimKey string
	}{
		{name: "exact equal", claimKey: testWorkerEnqueueToken},
		{name: "whitespace equal", claimKey: "  " + testWorkerEnqueueToken + "  "},
	}
	for _, variant := range variants {
		variant := variant
		t.Run(variant.name, func(t *testing.T) {
			t.Parallel()
			msg := requireWorkerEnqueueValidationError(
				t,
				workerEnqueueValidationConfig(testWorkerEnqueueToken, variant.claimKey),
			)
			assertWorkerEnqueueEqualClaimKeyError(t, msg)
		})
	}
}
