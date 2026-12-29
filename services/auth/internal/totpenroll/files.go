package totpenroll

import (
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const secretFileMode = 0o600

type restrictedFile struct {
	path  string
	label string
}

// readRestrictedSecretFile reads a secret file that must be a regular file
// with no group or world permission bits. Errors name the file and the
// problem, never the file content.
func readRestrictedSecretFile(f restrictedFile) (string, error) {
	if strings.TrimSpace(f.path) == "" {
		return "", fmt.Errorf("%s path is required", f.label)
	}
	info, err := os.Stat(f.path)
	if err != nil {
		return "", fmt.Errorf("%s %q: %w", f.label, f.path, err)
	}
	if !info.Mode().IsRegular() {
		return "", fmt.Errorf("%s %q must be a regular file", f.label, f.path)
	}
	if perm := info.Mode().Perm(); perm&0o077 != 0 {
		return "", fmt.Errorf(
			"%s %q must not be readable by group or others (mode %04o)", f.label, f.path, perm,
		)
	}
	data, err := os.ReadFile(f.path)
	if err != nil {
		return "", fmt.Errorf("%s %q: %w", f.label, f.path, err)
	}
	value := strings.TrimSpace(string(data))
	if value == "" {
		return "", fmt.Errorf("%s %q is empty", f.label, f.path)
	}
	if strings.ContainsAny(value, " \t\r\n") {
		return "", fmt.Errorf("%s %q must contain a single token", f.label, f.path)
	}
	return value, nil
}

type totpCodeSource struct {
	codeFile string
	stdin    io.Reader
}

// readTOTPCode accepts the code only from a restricted file or stdin. It never
// returns the input in an error and requires exactly six ASCII digits.
func readTOTPCode(src totpCodeSource) (string, error) {
	raw, err := src.readRaw()
	if err != nil {
		return "", err
	}
	code := totpCode(strings.TrimSpace(string(raw)))
	if !code.isSixDigits() {
		return "", errors.New("TOTP code must be exactly 6 digits")
	}
	return string(code), nil
}

func (s totpCodeSource) readRaw() ([]byte, error) {
	if strings.TrimSpace(s.codeFile) != "" {
		value, err := readRestrictedSecretFile(restrictedFile{path: s.codeFile, label: "TOTP code file"})
		if err != nil {
			return nil, err
		}
		return []byte(value), nil
	}
	if s.stdin == nil {
		return nil, errors.New("TOTP code is required on stdin or via -code-file")
	}
	data, err := io.ReadAll(io.LimitReader(s.stdin, 128))
	if err != nil {
		return nil, fmt.Errorf("read TOTP code from stdin: %w", err)
	}
	if len(strings.TrimSpace(string(data))) == 0 {
		return nil, errors.New("TOTP code is required on stdin or via -code-file")
	}
	return data, nil
}

type totpCode string

func (c totpCode) isSixDigits() bool {
	if len(c) != 6 {
		return false
	}
	for i := 0; i < len(c); i++ {
		if c[i] < '0' || c[i] > '9' {
			return false
		}
	}
	return true
}

type secretOutput struct {
	path  string
	value string
}

// writeSecretFile writes value to path atomically with mode 0600. A
// pre-existing destination is replaced rather than reused, so a broader
// permission bit or a symlink at path cannot survive the write.
func writeSecretFile(out secretOutput) error {
	if strings.TrimSpace(out.path) == "" {
		return errors.New("output path is required")
	}
	dir := filepath.Dir(out.path)
	tmp, err := os.CreateTemp(dir, ".ibex-totp-*")
	if err != nil {
		return fmt.Errorf("create temporary file for %q: %w", out.path, err)
	}
	tmpName := tmp.Name()
	defer func() { _ = os.Remove(tmpName) }()
	if err := writeAndSync(fileWrite{file: tmp, value: out.value}); err != nil {
		return fmt.Errorf("write %q: %w", out.path, err)
	}
	if err := os.Rename(tmpName, out.path); err != nil {
		return fmt.Errorf("replace %q: %w", out.path, err)
	}
	return nil
}

type fileWrite struct {
	file  *os.File
	value string
}

func writeAndSync(w fileWrite) error {
	if _, err := w.file.WriteString(w.value + "\n"); err != nil {
		_ = w.file.Close()
		return err
	}
	if err := w.file.Sync(); err != nil {
		_ = w.file.Close()
		return err
	}
	return w.file.Close()
}
