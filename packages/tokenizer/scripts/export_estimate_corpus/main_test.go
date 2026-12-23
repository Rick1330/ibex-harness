package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

type shortWriter struct{}

func (shortWriter) Write(p []byte) (int, error) {
	if len(p) == 0 {
		return 0, nil
	}
	return len(p) - 1, nil
}

type errorWriter struct{}

func (errorWriter) Write([]byte) (int, error) { return 0, os.ErrClosed }

func TestUnit_RunStdoutWriteFailures(t *testing.T) {
	var stderr bytes.Buffer
	if code := run([]string{"-source-commit", "abc"}, shortWriter{}, &stderr); code != 2 {
		t.Fatalf("short stdout write exit=%d want 2", code)
	}
	stderr.Reset()
	if code := run([]string{"-source-commit", "abc"}, errorWriter{}, &stderr); code != 2 {
		t.Fatalf("stdout write error exit=%d want 2", code)
	}
}

func TestUnit_RunParseFailure(t *testing.T) {
	var stdout, stderr bytes.Buffer
	if code := run(nil, &stdout, &stderr); code != 2 {
		t.Fatalf("missing source commit exit=%d want 2", code)
	}
}

func TestUnit_MainUsesExitFunc(t *testing.T) {
	prevExit := exitFunc
	var got int
	exitFunc = func(code int) { got = code }
	t.Cleanup(func() { exitFunc = prevExit })
	oldArgs := os.Args
	t.Cleanup(func() { os.Args = oldArgs })
	path := filepath.Join(t.TempDir(), "corpus.json")
	os.Args = []string{"export_estimate_corpus", "-o", path, "-source-commit", "abc"}
	main()
	if got != 0 {
		t.Fatalf("main exit=%d want 0", got)
	}
}
