package main

import (
	"bytes"
	"errors"
	"os"
	"os/exec"
	"strings"
	"testing"
)

func TestRun_NoArgsPrintsUsage(t *testing.T) {
	t.Parallel()
	var stdout, stderr bytes.Buffer
	code := run(nil, strings.NewReader(""), &stdout, &stderr)
	if code != 2 {
		t.Fatalf("exit=%d want 2 stderr=%s", code, stderr.String())
	}
	if !strings.Contains(stderr.String(), "usage: totp-enroll") {
		t.Fatalf("stderr missing usage: %q", stderr.String())
	}
	if stdout.Len() != 0 {
		t.Fatalf("stdout not empty: %q", stdout.String())
	}
}

func TestRun_UnknownSubcommand(t *testing.T) {
	t.Parallel()
	var stdout, stderr bytes.Buffer
	code := run([]string{"bogus"}, strings.NewReader(""), &stdout, &stderr)
	if code != 2 {
		t.Fatalf("exit=%d want 2 stderr=%s", code, stderr.String())
	}
	if !strings.Contains(stderr.String(), `unknown subcommand "bogus"`) {
		t.Fatalf("stderr missing unknown subcommand: %q", stderr.String())
	}
}

func TestMain_ExitsWithRunCode(t *testing.T) {
	if os.Getenv("IBEX_TOTP_ENROLL_MAIN_HELPER") == "1" {
		os.Args = os.Args[:1] // drop -test.run so main sees the no-arg usage path
		main()
		return
	}
	t.Parallel()
	// nosemgrep: go.lang.security.audit.dangerous-exec-command.dangerous-exec-command, go_subproc_rule-subproc -- test-only subprocess: runs this test binary's own helper entrypoint to observe main()'s exit code; argv is the test binary path plus a static -test.run pattern
	cmd := exec.Command(os.Args[0], "-test.run=^TestMain_ExitsWithRunCode$")
	cmd.Env = append(os.Environ(), "IBEX_TOTP_ENROLL_MAIN_HELPER=1")
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	var exitErr *exec.ExitError
	if !errors.As(err, &exitErr) || exitErr.ExitCode() != 2 {
		t.Fatalf("err=%v stdout=%s stderr=%s", err, stdout.String(), stderr.String())
	}
	if !strings.Contains(stderr.String(), "usage: totp-enroll") {
		t.Fatalf("stderr missing usage: %q", stderr.String())
	}
}
