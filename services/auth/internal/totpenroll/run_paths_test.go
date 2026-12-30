package totpenroll

import (
	"bytes"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/status"
)

type failingWriter struct {
	err error
}

func (w failingWriter) Write([]byte) (int, error) {
	return 0, w.err
}

func newTestRunner(stdin io.Reader, stdout, stderr io.Writer, dial dialFunc) *runner {
	return &runner{stdin: stdin, stdout: stdout, stderr: stderr, dial: dial}
}

func TestRun_UsageStderrWriteFailure(t *testing.T) {
	t.Parallel()
	failing := failingWriter{err: errors.New("stderr closed")}
	for _, argv := range [][]string{nil, {"bogus"}} {
		var stdout bytes.Buffer
		requireEqual(t, "stderr write failure exit", Run(argv, strings.NewReader(""), &stdout, failing), 1)
	}
}

func TestRun_FailStderrWriteFailure(t *testing.T) {
	t.Parallel()
	failing := failingWriter{err: errors.New("stderr closed")}
	r := newTestRunner(nil, io.Discard, failing, nil)
	code := r.run(commandArgs{argv: []string{"begin", "-addr", "a:1", "-insecure"}})
	requireEqual(t, "fail write exit", code, 1)
}

func TestRun_PositionalArgsStderrWriteFailure(t *testing.T) {
	t.Parallel()
	pat := writeTempFile(t, "pat", "ibex_pat_secret\n", 0o600)
	outPath := filepath.Join(t.TempDir(), "out")
	r := newTestRunner(nil, io.Discard, failingWriter{err: errors.New("stderr closed")}, nil)
	argv := []string{
		"begin", "-addr", "a:1", "-insecure", "-pat-file", pat,
		"-org-id", "org", "-user-id", "user", "-out", outPath, "extra",
	}
	requireEqual(t, "positional stderr write exit", r.run(commandArgs{argv: argv}), 1)
}

func TestRun_FlagParseAndValidationFailures(t *testing.T) {
	t.Parallel()
	pat := writeTempFile(t, "pat", "ibex_pat_secret\n", 0o600)
	for _, name := range []string{"-h", "-unknown-flag"} {
		var stderr bytes.Buffer
		code := Run([]string{"begin", name}, strings.NewReader(""), io.Discard, &stderr)
		requireExitCode(t, code, 2, stderr.String())
	}
	var confirmStderr bytes.Buffer
	code := Run([]string{"confirm", "-unknown-flag"}, strings.NewReader(""), io.Discard, &confirmStderr)
	requireExitCode(t, code, 2, confirmStderr.String())

	assertFailureDoesNotDial(t, "", []string{"confirm", "-insecure", "-pat-file", pat, "-org-id", "org", "-user-id", "user"})
	assertFailureDoesNotDial(t, "", []string{"confirm", "-addr", "a:1", "-insecure", "-pat-file", pat, "-user-id", "user"})
	assertFailureDoesNotDial(t, "", []string{"confirm", "-addr", "a:1", "-insecure", "-pat-file", pat, "-org-id", "org"})
	assertFailureDoesNotDial(t, "", []string{
		"confirm", "-addr", "a:1", "-insecure", "-pat-file", pat,
		"-org-id", "org", "-user-id", "user", "extra",
	})
	assertFailureDoesNotDial(t, "", []string{
		"begin", "-addr", "a:1", "-insecure", "-pat-file", pat,
		"-org-id", "org", "-user-id", "user",
	})
}

func TestConfirm_PrepareCallFailureDoesNotDial(t *testing.T) {
	t.Parallel()
	patBad := writeTempFile(t, "pat-bad", "ibex_pat_secret\n", 0o644)
	assertFailureDoesNotDial(t, "123456\n", []string{
		"confirm", "-addr", "a:1", "-insecure", "-pat-file", patBad,
		"-org-id", "org", "-user-id", "user",
	})
}

func beginArgv(pat, outPath string) []string {
	return []string{
		"begin", "-addr", "bufnet", "-insecure", "-pat-file", pat,
		"-org-id", "org-1", "-user-id", "user-1", "-out", outPath,
	}
}

func confirmArgv(pat string) []string {
	return []string{
		"confirm", "-addr", "bufnet", "-insecure", "-pat-file", pat,
		"-org-id", "org-1", "-user-id", "user-1",
	}
}

func TestBegin_DialFailure(t *testing.T) {
	t.Parallel()
	pat := writeTempFile(t, "pat", beginSecretPAT+"\n", 0o600)
	var stderr bytes.Buffer
	dial := func(string, credentials.TransportCredentials) (*grpc.ClientConn, error) {
		return nil, errors.New("connection refused")
	}
	runner := newTestRunner(nil, io.Discard, &stderr, dial)
	code := runner.run(commandArgs{argv: beginArgv(pat, filepath.Join(t.TempDir(), "out"))})
	requireExitCode(t, code, 1, stderr.String())
	requireContains(t, "dial error", stderr.String(), "dial AuthService")
	requireNotContains(t, "dial error secret", stderr.String(), beginSecretPAT)
}

func TestConfirm_DialFailure(t *testing.T) {
	t.Parallel()
	pat := writeTempFile(t, "pat", confirmSecretPAT+"\n", 0o600)
	var stderr bytes.Buffer
	dial := func(string, credentials.TransportCredentials) (*grpc.ClientConn, error) {
		return nil, errors.New("connection refused")
	}
	runner := newTestRunner(strings.NewReader("123456\n"), io.Discard, &stderr, dial)
	code := runner.run(commandArgs{argv: confirmArgv(pat)})
	requireExitCode(t, code, 1, stderr.String())
	requireContains(t, "dial error", stderr.String(), "dial AuthService")
}

func TestCLI_AuthServiceAndStdoutErrors(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name       string
		fake       *fakeAuthServer
		subcommand string
		pat        string
		stdin      string
		failStdout bool
		wantError  string
	}{
		{
			name:       "begin auth service error",
			fake:       &fakeAuthServer{beginErr: status.Error(codes.PermissionDenied, "denied")},
			subcommand: subcommandBegin,
			pat:        beginSecretPAT,
			wantError:  "begin TOTP enrollment",
		},
		{
			name:       "confirm auth service error",
			fake:       &fakeAuthServer{confirmErr: status.Error(codes.PermissionDenied, "denied")},
			subcommand: subcommandConfirm,
			pat:        confirmSecretPAT,
			stdin:      "123456\n",
			wantError:  "confirm TOTP enrollment",
		},
		{
			name:       "begin stdout write failure",
			fake:       &fakeAuthServer{beginURI: beginURI},
			subcommand: subcommandBegin,
			pat:        beginSecretPAT,
			failStdout: true,
			wantError:  "write standard output",
		},
		{
			name:       "confirm stdout write failure",
			fake:       &fakeAuthServer{},
			subcommand: subcommandConfirm,
			pat:        confirmSecretPAT,
			stdin:      "123456\n",
			failStdout: true,
			wantError:  "write standard output",
		},
	}
	for _, tc := range cases {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			patPath := writeTempFile(t, "pat", tc.pat+"\n", 0o600)
			argv := confirmArgv(patPath)
			if tc.subcommand == subcommandBegin {
				argv = beginArgv(patPath, filepath.Join(t.TempDir(), "out"))
			}
			var stdout io.Writer = io.Discard
			if tc.failStdout {
				stdout = failingWriter{err: errors.New("stdout closed")}
			}
			var stderr bytes.Buffer
			r := newTestRunner(strings.NewReader(tc.stdin), stdout, &stderr, startFakeAuth(t, tc.fake))
			code := r.run(commandArgs{argv: argv})
			requireExitCode(t, code, 1, stderr.String())
			requireContains(t, tc.name, stderr.String(), tc.wantError)
			requireNotContains(t, tc.name+" secret", stderr.String(), tc.pat)
		})
	}
}

func TestBegin_InvalidURIResponse(t *testing.T) {
	t.Parallel()
	f := newCLIFixture(t, &fakeAuthServer{beginURI: "https://example.invalid/enroll"}, beginSecretPAT)
	outPath := filepath.Join(t.TempDir(), "out")
	code, _, stderr := f.run(t, nil, "begin", "-out", outPath)
	requireExitCode(t, code, 1, stderr)
	requireContains(t, "invalid uri", stderr, "invalid enrollment URI")
	if _, err := os.Stat(outPath); !os.IsNotExist(err) {
		t.Fatalf("output file exists after invalid URI: err=%v", err)
	}
}

func TestBegin_OutputWriteError(t *testing.T) {
	t.Parallel()
	f := newBeginFixture(t)
	outPath := filepath.Join(t.TempDir(), "missing", "out")
	code, _, stderr := f.run(t, nil, "begin", "-out", outPath)
	requireExitCode(t, code, 1, stderr)
	requireContains(t, "output error", stderr, "create temporary file")
	requireNotContains(t, "output error secret", stderr, "RAWSECRET")
}
