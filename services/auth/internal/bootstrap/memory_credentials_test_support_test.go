package bootstrap

import (
	"strings"
	"testing"
)

func assertNoSecretEcho(t *testing.T, err error, secrets ...string) {
	t.Helper()
	for _, secret := range secrets {
		assertNoSecretEchoOne(t, err, secret)
	}
}

func assertNoSecretEchoOne(t *testing.T, err error, secret string) {
	t.Helper()
	if secret == "" {
		return
	}
	if strings.Contains(err.Error(), secret) {
		t.Fatal("validation error echoed a secret value")
	}
}

func rawEntry(org, agent, bearer string) string {
	return `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":"` + bearer + `"}]`
}

func assertCredentialErrorContains(t *testing.T, err error, want string) {
	t.Helper()
	if err == nil {
		t.Fatalf("expected error containing %q, got nil", want)
	}
	if !strings.Contains(err.Error(), want) {
		t.Fatalf("error = %v, want substring %q", err, want)
	}
}
