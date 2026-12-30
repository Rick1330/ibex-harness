package totpenroll

import (
	"bytes"
	"context"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/test/bufconn"
)

type recordedCall struct {
	auth   string
	orgID  string
	userID string
	code   string
	calls  int
}

type fakeAuthServer struct {
	authv1.UnimplementedAuthServiceServer
	mu         sync.Mutex
	begin      recordedCall
	confirm    recordedCall
	beginURI   string
	beginErr   error
	confirmErr error
}

func (f *fakeAuthServer) BeginTotpEnrollment(ctx context.Context, req *authv1.BeginTotpEnrollmentRequest) (*authv1.BeginTotpEnrollmentResponse, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.begin.calls++
	f.begin.auth = incomingAuth(ctx)
	f.begin.orgID = req.GetOrgId()
	f.begin.userID = req.GetUserId()
	if f.beginErr != nil {
		return nil, f.beginErr
	}
	return &authv1.BeginTotpEnrollmentResponse{OtpauthUri: f.beginURI}, nil
}

func (f *fakeAuthServer) ConfirmTotpEnrollment(ctx context.Context, req *authv1.ConfirmTotpEnrollmentRequest) (*authv1.ConfirmTotpEnrollmentResponse, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.confirm.calls++
	f.confirm.auth = incomingAuth(ctx)
	f.confirm.orgID = req.GetOrgId()
	f.confirm.userID = req.GetUserId()
	f.confirm.code = req.GetTotpCode()
	if f.confirmErr != nil {
		return nil, f.confirmErr
	}
	return &authv1.ConfirmTotpEnrollmentResponse{}, nil
}

func incomingAuth(ctx context.Context) string {
	md, ok := metadata.FromIncomingContext(ctx)
	if !ok {
		return ""
	}
	vals := md.Get("authorization")
	if len(vals) == 0 {
		return ""
	}
	return vals[0]
}

func startFakeAuth(t *testing.T, fake *fakeAuthServer) dialFunc {
	t.Helper()
	lis := bufconn.Listen(1024 * 1024)
	srv := grpc.NewServer(grpc.Creds(insecure.NewCredentials()))
	authv1.RegisterAuthServiceServer(srv, fake)
	go func() { _ = srv.Serve(lis) }() //nolint:errcheck // test server stopped via cleanup
	t.Cleanup(srv.Stop)
	return func(_ string, creds credentials.TransportCredentials) (*grpc.ClientConn, error) {
		return grpc.NewClient("passthrough:///bufnet",
			grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
				return lis.DialContext(ctx)
			}),
			grpc.WithTransportCredentials(creds),
		)
	}
}

func writeTempFile(t *testing.T, name, content string, mode os.FileMode) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), name)
	if err := os.WriteFile(path, []byte(content), mode); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, mode); err != nil {
		t.Fatal(err)
	}
	return path
}

func requireEqual[T comparable](t *testing.T, label string, got, want T) {
	t.Helper()
	if got != want {
		t.Fatalf("%s: got %v want %v", label, got, want)
	}
}

func requireNoError(t *testing.T, label string, err error) {
	t.Helper()
	if err != nil {
		t.Fatalf("%s: %v", label, err)
	}
}

func requireError(t *testing.T, label string, err error) {
	t.Helper()
	if err == nil {
		t.Fatalf("%s: expected error", label)
	}
}

func requireExitCode(t *testing.T, got, want int, stderr string) {
	t.Helper()
	if got != want {
		t.Fatalf("exit=%d want=%d stderr=%s", got, want, stderr)
	}
}

func requireContains(t *testing.T, label, haystack, needle string) {
	t.Helper()
	if !strings.Contains(haystack, needle) {
		t.Fatalf("%s: %q does not contain %q", label, haystack, needle)
	}
}

func requireNotContains(t *testing.T, label, haystack, needle string) {
	t.Helper()
	if strings.Contains(haystack, needle) {
		t.Fatalf("%s: %q contains forbidden %q", label, haystack, needle)
	}
}

func TestRun_UsageErrors(t *testing.T) {
	t.Parallel()
	var out, errBuf bytes.Buffer
	requireEqual(t, "no args exit", Run(nil, strings.NewReader(""), &out, &errBuf), 2)
	requireEqual(t, "bad subcommand exit", Run([]string{"nope"}, strings.NewReader(""), &out, &errBuf), 2)
}

func TestRun_FlagValidationDoesNotDial(t *testing.T) {
	t.Parallel()
	pat := writeTempFile(t, "pat", "ibex_pat_org_secret\n", 0o600)
	ca := writeTempFile(t, "ca.pem", "not a cert", 0o644)
	outPath := filepath.Join(t.TempDir(), "out")
	cases := [][]string{
		{"begin", "-org-id", "org", "-user-id", "user", "-pat-file", pat, "-out", outPath},
		{"begin", "-addr", "a:1", "-user-id", "user", "-pat-file", pat, "-out", outPath},
		{"begin", "-addr", "a:1", "-org-id", "org", "-pat-file", pat, "-out", outPath},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-out", outPath},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-pat-file", pat},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-pat-file", pat, "-out", outPath, "extra"},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-pat-file", pat, "-out", outPath, "-insecure", "-ca-file", ca},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-pat-file", pat, "-out", outPath},
		{"begin", "-addr", "a:1", "-org-id", "org", "-user-id", "user", "-pat-file", pat, "-out", outPath, "-ca-file", ca, "-cert-file", ca},
	}
	for _, args := range cases {
		assertFailureDoesNotDial(t, "", args)
	}
}

func assertFailureDoesNotDial(t *testing.T, stdin string, args []string) {
	t.Helper()
	called := false
	var stderr bytes.Buffer
	r := &runner{
		stdin: strings.NewReader(stdin), stdout: &bytes.Buffer{}, stderr: &stderr,
		dial: func(string, credentials.TransportCredentials) (*grpc.ClientConn, error) {
			called = true
			return nil, nil
		},
	}
	if code := r.run(commandArgs{argv: args}); code != 2 {
		t.Fatalf("args %v: exit=%d want 2 stderr=%s", args, code, stderr.String())
	}
	if called {
		t.Fatalf("args %v: dial called despite invalid input", args)
	}
}

func readPATFile(path string) (string, error) {
	return readRestrictedSecretFile(restrictedFile{path: path, label: "PAT file"})
}

func TestReadRestrictedSecretFile_AcceptsRestrictedFiles(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name string
		mode os.FileMode
		body string
	}{
		{"mode 0600 trims", 0o600, "  ibex_pat_secret\n"},
		{"mode 0400 read-only", 0o400, "ibex_pat_secret\n"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			path := writeTempFile(t, "pat", tc.body, tc.mode)
			got, err := readPATFile(path)
			requireNoError(t, "read", err)
			requireEqual(t, "value", got, "ibex_pat_secret")
		})
	}
}

func TestReadRestrictedSecretFile_RejectsInvalidFiles(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name    string
		setup   func(t *testing.T) string
		errPart string
		leak    string
	}{
		{
			name:    "mode 0644",
			setup:   func(t *testing.T) string { return writeTempFile(t, "pat-bad", "ibex_pat_secret\n", 0o644) },
			errPart: "mode 0644",
			leak:    "ibex_pat_secret",
		},
		{name: "directory", setup: func(t *testing.T) string { return t.TempDir() }},
		{name: "empty", setup: func(t *testing.T) string { return writeTempFile(t, "empty", " \n", 0o600) }},
		{name: "multiline", setup: func(t *testing.T) string { return writeTempFile(t, "multi", "a\nb\n", 0o600) }},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			_, err := readPATFile(tc.setup(t))
			requireError(t, tc.name, err)
			if tc.errPart != "" {
				requireContains(t, tc.name, err.Error(), tc.errPart)
			}
			if tc.leak != "" {
				requireNotContains(t, tc.name, err.Error(), tc.leak)
			}
		})
	}
}

func TestReadTOTPCode_FromStdin(t *testing.T) {
	t.Parallel()
	got, err := readTOTPCode(totpCodeSource{stdin: strings.NewReader("123456\n")})
	requireNoError(t, "stdin read", err)
	requireEqual(t, "stdin code", got, "123456")
}

func TestReadTOTPCode_FromFile(t *testing.T) {
	t.Parallel()
	file := writeTempFile(t, "code", "654321\n", 0o600)
	got, err := readTOTPCode(totpCodeSource{codeFile: file})
	requireNoError(t, "file read", err)
	requireEqual(t, "file code", got, "654321")
}

func TestReadTOTPCode_RejectsInvalidStdin(t *testing.T) {
	t.Parallel()
	cases := []string{"", "12345", "1234567", "12a456", " 12345\n"}
	for _, bad := range cases {
		_, err := readTOTPCode(totpCodeSource{stdin: strings.NewReader(bad)})
		requireError(t, "bad stdin code", err)
		if bad != "" {
			requireNotContains(t, "stdin error leak", err.Error(), strings.TrimSpace(bad))
		}
	}
}

func TestReadTOTPCode_RejectsBroadPermissionFile(t *testing.T) {
	t.Parallel()
	badFile := writeTempFile(t, "code-bad", "654321\n", 0o640)
	_, err := readTOTPCode(totpCodeSource{codeFile: badFile})
	requireError(t, "broad-permission code file", err)
}

const (
	beginSecretPAT   = "ibex_pat_org_super_secret_value"
	beginURI         = "otpauth://totp/IBEX:user?secret=RAWSECRET&issuer=IBEX"
	confirmSecretPAT = "ibex_pat_org_confirm_secret"
)

type cliFixture struct {
	fake    *fakeAuthServer
	pat     string
	patPath string
}

func newCLIFixture(t *testing.T, fake *fakeAuthServer, pat string) cliFixture {
	t.Helper()
	return cliFixture{
		fake:    fake,
		pat:     pat,
		patPath: writeTempFile(t, "pat", pat+"\n", 0o600),
	}
}

func newBeginFixture(t *testing.T) cliFixture {
	t.Helper()
	return newCLIFixture(t, &fakeAuthServer{beginURI: beginURI}, beginSecretPAT)
}

func (f cliFixture) run(t *testing.T, stdin io.Reader, subcommand string, extra ...string) (int, string, string) {
	t.Helper()
	var stdout, stderr bytes.Buffer
	r := &runner{stdin: stdin, stdout: &stdout, stderr: &stderr, dial: startFakeAuth(t, f.fake)}
	argv := append([]string{
		subcommand, "-addr", "bufnet", "-insecure", "-pat-file", f.patPath,
		"-org-id", "org-1", "-user-id", "user-1",
	}, extra...)
	code := r.run(commandArgs{argv: argv})
	return code, stdout.String(), stderr.String()
}

func writePreexistingOutput(t *testing.T, path string) {
	t.Helper()
	requireNoError(t, "seed out file", os.WriteFile(path, []byte("old"), 0o644))
	requireNoError(t, "seed out mode", os.Chmod(path, 0o644))
}

func TestBegin_WritesRestrictedOutFile(t *testing.T) {
	t.Parallel()
	f := newBeginFixture(t)
	outFile := filepath.Join(t.TempDir(), "enroll.uri")
	writePreexistingOutput(t, outFile)
	code, _, stderr := f.run(t, nil, "begin", "-out", outFile)
	requireExitCode(t, code, 0, stderr)
	// nosemgrep: go_filesystem_rule-fileread -- test-controlled temp path (t.TempDir) reading the CLI output written by the test itself
	data, err := os.ReadFile(outFile)
	requireNoError(t, "read out", err)
	requireEqual(t, "out content", string(data), beginURI+"\n")
	info, err := os.Stat(outFile)
	requireNoError(t, "stat out", err)
	requireEqual(t, "out mode", info.Mode().Perm(), os.FileMode(0o600))
}

func TestBegin_PrintsPathOnlyAndDoesNotLeakSecrets(t *testing.T) {
	t.Parallel()
	f := newBeginFixture(t)
	outFile := filepath.Join(t.TempDir(), "enroll.uri")
	code, stdout, stderr := f.run(t, nil, "begin", "-out", outFile)
	requireExitCode(t, code, 0, stderr)
	requireContains(t, "stdout path", stdout, outFile)
	requireNotContains(t, "stdout uri", stdout, "otpauth://")
	requireNotContains(t, "stdout pat", stdout, f.pat)
	requireNotContains(t, "stderr pat", stderr, f.pat)
	requireNotContains(t, "stderr uri secret", stderr, "RAWSECRET")
}

func TestBegin_SendsPATAndIdentity(t *testing.T) {
	t.Parallel()
	f := newBeginFixture(t)
	outFile := filepath.Join(t.TempDir(), "enroll.uri")
	code, _, stderr := f.run(t, nil, "begin", "-out", outFile)
	requireExitCode(t, code, 0, stderr)
	requireEqual(t, "begin calls", f.fake.begin.calls, 1)
	requireEqual(t, "begin auth", f.fake.begin.auth, "Bearer "+beginSecretPAT)
	requireEqual(t, "begin org", f.fake.begin.orgID, "org-1")
	requireEqual(t, "begin user", f.fake.begin.userID, "user-1")
}

func newConfirmFixture(t *testing.T) cliFixture {
	t.Helper()
	return newCLIFixture(t, &fakeAuthServer{}, confirmSecretPAT)
}

func TestConfirm_FromStdinSendsCode(t *testing.T) {
	t.Parallel()
	f := newConfirmFixture(t)
	code, stdout, stderr := f.run(t, strings.NewReader("123456\n"), "confirm")
	requireExitCode(t, code, 0, stderr)
	requireEqual(t, "confirm calls", f.fake.confirm.calls, 1)
	requireEqual(t, "confirm code", f.fake.confirm.code, "123456")
	requireEqual(t, "confirm auth", f.fake.confirm.auth, "Bearer "+confirmSecretPAT)
	requireNotContains(t, "stdout code", stdout, "123456")
	requireNotContains(t, "stdout pat", stdout, confirmSecretPAT)
}

func TestConfirm_FromFileSendsCode(t *testing.T) {
	t.Parallel()
	f := newConfirmFixture(t)
	codeFile := writeTempFile(t, "code", "654321\n", 0o600)
	code, _, stderr := f.run(t, nil, "confirm", "-code-file", codeFile)
	requireExitCode(t, code, 0, stderr)
	requireEqual(t, "confirm calls", f.fake.confirm.calls, 1)
	requireEqual(t, "confirm code", f.fake.confirm.code, "654321")
}

func TestRun_InvalidInputsDoNotDial(t *testing.T) {
	t.Parallel()
	patBad := writeTempFile(t, "pat-bad", "ibex_pat_secret\n", 0o644)
	pat := writeTempFile(t, "pat", "ibex_pat_secret\n", 0o600)
	codeFileBad := writeTempFile(t, "code-bad", "123456\n", 0o644)
	caBad := writeTempFile(t, "ca", "garbage", 0o644)
	outPath := filepath.Join(t.TempDir(), "out")
	cases := []struct {
		name  string
		stdin string
		args  []string
	}{
		{
			name: "bad PAT perms",
			args: []string{"begin", "-addr", "bufnet", "-insecure", "-pat-file", patBad, "-org-id", "org", "-user-id", "user", "-out", outPath},
		},
		{
			name:  "bad code stdin",
			stdin: "12345\n",
			args:  []string{"confirm", "-addr", "bufnet", "-insecure", "-pat-file", pat, "-org-id", "org", "-user-id", "user"},
		},
		{
			name: "bad code file perms",
			args: []string{"confirm", "-addr", "bufnet", "-insecure", "-pat-file", pat, "-org-id", "org", "-user-id", "user", "-code-file", codeFileBad},
		},
		{
			name: "bad CA file",
			args: []string{"begin", "-addr", "bufnet", "-ca-file", caBad, "-pat-file", pat, "-org-id", "org", "-user-id", "user", "-out", outPath},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			assertFailureDoesNotDial(t, tc.stdin, tc.args)
		})
	}
}
