// Package totpenroll implements the internal operator CLI for AuthService TOTP
// enrollment. Enrollment is not exposed through the Console or the public API;
// an operator must confirm a TOTP secret before session-bound step-up works.
package totpenroll

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"
	"time"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
)

const (
	subcommandBegin    = "begin"
	subcommandConfirm  = "confirm"
	callTimeout        = 30 * time.Second
	maxIdentifierBytes = 128
)

type dialFunc func(target string, creds credentials.TransportCredentials) (*grpc.ClientConn, error)

type commandArgs struct {
	argv []string
}

type runner struct {
	stdin  io.Reader
	stdout io.Writer
	stderr io.Writer
	dial   dialFunc
}

// Run executes totp-enroll and returns a process exit code.
func Run(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	r := &runner{stdin: stdin, stdout: stdout, stderr: stderr, dial: defaultDial}
	return r.run(commandArgs{argv: args})
}

func defaultDial(target string, creds credentials.TransportCredentials) (*grpc.ClientConn, error) {
	return grpc.NewClient(target, grpc.WithTransportCredentials(creds))
}

// writeLine writes one newline-terminated line and reports the write error so
// CLI output failures are never silently discarded.
func writeLine(w io.Writer, format string, args ...any) error {
	_, err := fmt.Fprintf(w, format+"\n", args...)
	return err
}

func (r *runner) run(args commandArgs) int {
	if len(args.argv) == 0 {
		return r.writeToStderrOr(2, "usage: totp-enroll <begin|confirm> [flags]")
	}
	subcommand, rest := args.argv[0], commandArgs{argv: args.argv[1:]}
	switch subcommand {
	case subcommandBegin:
		return r.runBegin(rest)
	case subcommandConfirm:
		return r.runConfirm(rest)
	default:
		return r.writeToStderrOr(2, "totp-enroll: unknown subcommand %q", subcommand)
	}
}

// writeToStderrOr writes one diagnostic line to stderr and returns code unless
// the write itself fails, in which case it returns 1 so output errors are
// never silently discarded.
func (r *runner) writeToStderrOr(code int, format string, args ...any) int {
	if err := writeLine(r.stderr, format, args...); err != nil {
		return 1
	}
	return code
}

type commonFlags struct {
	addr     string
	caFile   string
	certFile string
	keyFile  string
	insecure bool
	patFile  string
	orgID    string
	userID   string
}

func (c *commonFlags) add(fs *flag.FlagSet) {
	fs.StringVar(&c.addr, "addr", "", "AuthService gRPC address (host:port); required")
	fs.StringVar(&c.caFile, "ca-file", "", "PEM CA bundle for AuthService TLS; required unless -insecure")
	fs.StringVar(&c.certFile, "cert-file", "", "optional PEM client certificate for mTLS")
	fs.StringVar(&c.keyFile, "key-file", "", "optional PEM client key for mTLS")
	fs.BoolVar(&c.insecure, "insecure", false, "use plaintext gRPC (development only)")
	fs.StringVar(&c.patFile, "pat-file", "", "path to a 0600 user PAT file; required")
	fs.StringVar(&c.orgID, "org-id", "", "organization UUID (must match the PAT owner); required")
	fs.StringVar(&c.userID, "user-id", "", "user UUID (must match the PAT owner); required")
}

func (c *commonFlags) validate() error {
	c.addr = strings.TrimSpace(c.addr)
	c.caFile = strings.TrimSpace(c.caFile)
	c.certFile = strings.TrimSpace(c.certFile)
	c.keyFile = strings.TrimSpace(c.keyFile)
	c.patFile = strings.TrimSpace(c.patFile)
	c.orgID = strings.TrimSpace(c.orgID)
	c.userID = strings.TrimSpace(c.userID)
	if c.addr == "" {
		return errors.New("-addr is required")
	}
	if err := (flagIdentifier{name: "-org-id", value: c.orgID}).validate(); err != nil {
		return err
	}
	if err := (flagIdentifier{name: "-user-id", value: c.userID}).validate(); err != nil {
		return err
	}
	if c.patFile == "" {
		return errors.New("-pat-file is required")
	}
	return c.validateTransport()
}

func (c *commonFlags) validateTransport() error {
	if c.insecure {
		return c.validateInsecureTransport()
	}
	return c.validateTLSTransport()
}

func (c *commonFlags) validateInsecureTransport() error {
	if c.hasTLSFiles() {
		return errors.New("-insecure cannot be combined with TLS file flags")
	}
	return nil
}

func (c *commonFlags) hasTLSFiles() bool {
	return c.caFile != "" || c.certFile != "" || c.keyFile != ""
}

func (c *commonFlags) validateTLSTransport() error {
	if c.caFile == "" {
		return errors.New("-ca-file is required unless -insecure is set")
	}
	if (c.certFile == "") != (c.keyFile == "") {
		return errors.New("-cert-file and -key-file must be set together")
	}
	return nil
}

type flagIdentifier struct {
	name  string
	value string
}

func (id flagIdentifier) validate() error {
	if id.value == "" {
		return fmt.Errorf("%s is required", id.name)
	}
	if len(id.value) > maxIdentifierBytes {
		return fmt.Errorf("%s must be at most %d bytes", id.name, maxIdentifierBytes)
	}
	if strings.ContainsAny(id.value, " \t\r\n") {
		return fmt.Errorf("%s must not contain whitespace", id.name)
	}
	return nil
}

func (r *runner) runBegin(args commandArgs) int {
	common, outFile, code := r.parseBeginArgs(args)
	if code != 0 {
		return code
	}
	pat, creds, err := prepareCall(common)
	if err != nil {
		return r.fail(2, err)
	}
	conn, err := r.dial(common.addr, creds)
	if err != nil {
		return r.fail(1, fmt.Errorf("dial AuthService: %w", err))
	}
	defer func() { _ = conn.Close() }()
	ctx, cancel := pat.context()
	defer cancel()
	resp, err := authv1.NewAuthServiceClient(conn).BeginTotpEnrollment(ctx, &authv1.BeginTotpEnrollmentRequest{
		OrgId: common.orgID, UserId: common.userID,
	})
	if err != nil {
		return r.fail(1, fmt.Errorf("begin TOTP enrollment: %w", err))
	}
	uri := strings.TrimSpace(resp.GetOtpauthUri())
	if !strings.HasPrefix(uri, "otpauth://") {
		return r.fail(1, errors.New("AuthService returned an invalid enrollment URI"))
	}
	if err := writeSecretFile(secretOutput{path: outFile, value: uri}); err != nil {
		return r.fail(1, err)
	}
	if err := writeLine(r.stdout, "TOTP enrollment URI written to %s", outFile); err != nil {
		return r.fail(1, fmt.Errorf("write standard output: %w", err))
	}
	return 0
}

func (r *runner) parseBeginArgs(args commandArgs) (commonFlags, string, int) {
	fs := flag.NewFlagSet("totp-enroll begin", flag.ContinueOnError)
	fs.SetOutput(r.stderr)
	var common commonFlags
	common.add(fs)
	outFile := fs.String("out", "", "path to write the otpauth:// URI (created with mode 0600); required")
	if code, ok := r.parseArgs(fs, args); !ok {
		return commonFlags{}, "", code
	}
	if err := common.validate(); err != nil {
		return commonFlags{}, "", r.fail(2, err)
	}
	out := strings.TrimSpace(*outFile)
	if out == "" {
		return commonFlags{}, "", r.fail(2, errors.New("-out is required"))
	}
	return common, out, 0
}

func (r *runner) runConfirm(args commandArgs) int {
	common, codeFile, code := r.parseConfirmArgs(args)
	if code != 0 {
		return code
	}
	totpCode, err := readTOTPCode(totpCodeSource{codeFile: codeFile, stdin: r.stdin})
	if err != nil {
		return r.fail(2, err)
	}
	pat, creds, err := prepareCall(common)
	if err != nil {
		return r.fail(2, err)
	}
	conn, err := r.dial(common.addr, creds)
	if err != nil {
		return r.fail(1, fmt.Errorf("dial AuthService: %w", err))
	}
	defer func() { _ = conn.Close() }()
	ctx, cancel := pat.context()
	defer cancel()
	if _, err := authv1.NewAuthServiceClient(conn).ConfirmTotpEnrollment(ctx, &authv1.ConfirmTotpEnrollmentRequest{
		OrgId: common.orgID, UserId: common.userID, TotpCode: totpCode,
	}); err != nil {
		return r.fail(1, fmt.Errorf("confirm TOTP enrollment: %w", err))
	}
	if err := writeLine(r.stdout, "TOTP enrollment confirmed"); err != nil {
		return r.fail(1, fmt.Errorf("write standard output: %w", err))
	}
	return 0
}

func (r *runner) parseConfirmArgs(args commandArgs) (commonFlags, string, int) {
	fs := flag.NewFlagSet("totp-enroll confirm", flag.ContinueOnError)
	fs.SetOutput(r.stderr)
	var common commonFlags
	common.add(fs)
	codeFile := fs.String("code-file", "", "path to a 0600 file containing the 6-digit code (default: stdin)")
	if code, ok := r.parseArgs(fs, args); !ok {
		return commonFlags{}, "", code
	}
	if err := common.validate(); err != nil {
		return commonFlags{}, "", r.fail(2, err)
	}
	return common, strings.TrimSpace(*codeFile), 0
}

func (r *runner) parseArgs(fs *flag.FlagSet, args commandArgs) (int, bool) {
	if err := fs.Parse(args.argv); err != nil {
		return 2, false
	}
	if fs.NArg() != 0 {
		if err := writeLine(r.stderr, "totp-enroll: unexpected positional arguments"); err != nil {
			return 1, false
		}
		return 2, false
	}
	return 0, true
}

func prepareCall(common commonFlags) (bearerToken, credentials.TransportCredentials, error) {
	pat, err := readRestrictedSecretFile(restrictedFile{path: common.patFile, label: "PAT file"})
	if err != nil {
		return bearerToken{}, nil, err
	}
	creds, err := transportCredentials(common)
	if err != nil {
		return bearerToken{}, nil, err
	}
	return bearerToken{value: pat}, creds, nil
}

type bearerToken struct {
	value string
}

func (t bearerToken) context() (context.Context, context.CancelFunc) {
	ctx, cancel := context.WithTimeout(context.Background(), callTimeout)
	ctx = metadata.AppendToOutgoingContext(ctx, "authorization", "Bearer "+t.value)
	return ctx, cancel
}

func transportCredentials(c commonFlags) (credentials.TransportCredentials, error) {
	if c.insecure {
		return insecure.NewCredentials(), nil
	}
	caPEM, err := os.ReadFile(c.caFile)
	if err != nil {
		return nil, fmt.Errorf("read CA file %q: %w", c.caFile, err)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(caPEM) {
		return nil, fmt.Errorf("CA file %q contains no PEM certificates", c.caFile)
	}
	tlsConfig := &tls.Config{RootCAs: pool, MinVersion: tls.VersionTLS12}
	if c.certFile != "" {
		pair, err := tls.LoadX509KeyPair(c.certFile, c.keyFile)
		if err != nil {
			return nil, fmt.Errorf("load client certificate: %w", err)
		}
		tlsConfig.Certificates = []tls.Certificate{pair}
	}
	return credentials.NewTLS(tlsConfig), nil
}

func (r *runner) fail(code int, err error) int {
	if writeErr := writeLine(r.stderr, "totp-enroll: %v", err); writeErr != nil {
		return 1
	}
	return code
}
