package totpenroll

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type failingReader struct {
	err error
}

func (r failingReader) Read([]byte) (int, error) {
	return 0, r.err
}

func TestReadRestrictedSecretFile_PathErrors(t *testing.T) {
	t.Parallel()
	for _, path := range []string{"", " \t\n"} {
		_, err := readPATFile(path)
		requireError(t, "empty path", err)
		requireContains(t, "empty path message", err.Error(), "path is required")
	}
	missing := filepath.Join(t.TempDir(), "absent")
	_, err := readPATFile(missing)
	requireError(t, "missing path", err)
	requireContains(t, "missing path message", err.Error(), "PAT file")
}

func TestReadRestrictedSecretFile_ReadFailure(t *testing.T) {
	t.Parallel()
	// /proc/self/mem is a regular 0600 file whose read fails at offset 0.
	_, err := readPATFile("/proc/self/mem")
	requireError(t, "read failure", err)
	requireContains(t, "read failure label", err.Error(), "PAT file")
}

func TestReadRestrictedSecretFile_RejectsEmbeddedWhitespace(t *testing.T) {
	t.Parallel()
	path := writeTempFile(t, "pat-space", "token with space\n", 0o600)
	_, err := readPATFile(path)
	requireError(t, "embedded whitespace", err)
	requireContains(t, "embedded whitespace message", err.Error(), "must contain a single token")
	requireNotContains(t, "embedded whitespace leak", err.Error(), "token with space")
}

func TestReadTOTPCode_StdinSourceErrors(t *testing.T) {
	t.Parallel()
	_, err := readTOTPCode(totpCodeSource{})
	requireError(t, "nil stdin", err)
	requireContains(t, "nil stdin message", err.Error(), "TOTP code is required")

	_, err = readTOTPCode(totpCodeSource{stdin: failingReader{err: errors.New("read failed")}})
	requireError(t, "stdin read error", err)
	requireContains(t, "stdin read error message", err.Error(), "read TOTP code from stdin")

	_, err = readTOTPCode(totpCodeSource{stdin: strings.NewReader("   \n")})
	requireError(t, "whitespace stdin", err)
	requireContains(t, "whitespace stdin message", err.Error(), "TOTP code is required")
}

func TestWriteSecretFile_PathErrors(t *testing.T) {
	t.Parallel()
	for _, path := range []string{"", "  \n"} {
		err := writeSecretFile(secretOutput{path: path, value: "v"})
		requireError(t, "empty output path", err)
		requireContains(t, "empty output path message", err.Error(), "output path is required")
	}
	missingDir := filepath.Join(t.TempDir(), "missing")
	err := writeSecretFile(secretOutput{
		path:  filepath.Join(missingDir, "out"),
		value: "otpauth://totp/x",
	})
	requireError(t, "missing directory", err)
	requireContains(t, "missing directory message", err.Error(), "create temporary file")
}

func TestWriteSecretFile_RenameFailureCleansTempFile(t *testing.T) {
	t.Parallel()
	dir := t.TempDir()
	target := filepath.Join(dir, "existing-dir")
	requireNoError(t, "create target dir", os.Mkdir(target, 0o700))
	err := writeSecretFile(secretOutput{path: target, value: "otpauth://totp/x"})
	requireError(t, "rename failure", err)
	requireContains(t, "rename failure message", err.Error(), "replace")
	entries, readErr := os.ReadDir(dir)
	requireNoError(t, "read dir", readErr)
	requireEqual(t, "remaining entries", len(entries), 1)
}

func TestWriteAndSync_WriteFailure(t *testing.T) {
	t.Parallel()
	path := writeTempFile(t, "readonly-target", "", 0o600)
	// nosemgrep: go_filesystem_rule-fileread -- test-controlled path under t.TempDir(); the test opens its own empty file read-only to force a write failure
	file, err := os.Open(path)
	requireNoError(t, "open read-only", err)
	err = writeAndSync(fileWrite{file: file, value: "otpauth://totp/x"})
	requireError(t, "write failure", err)
}

func TestWriteAndSync_SyncFailure(t *testing.T) {
	t.Parallel()
	reader, writer, err := os.Pipe()
	requireNoError(t, "create pipe", err)
	defer func() { _ = reader.Close() }()
	err = writeAndSync(fileWrite{file: writer, value: "otpauth://totp/x"})
	requireError(t, "sync failure", err)
}
