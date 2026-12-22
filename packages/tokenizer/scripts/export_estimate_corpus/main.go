// Command export_estimate_corpus writes the deterministic P2-17 OpenAI-family
// token-estimate corpus with exact counts from the offline Go tokenizer.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"
)

var (
	exitFunc   = os.Exit
	jsonEncode = func(enc *json.Encoder, v any) error { return enc.Encode(v) }
)

func main() {
	exitFunc(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	outPath, sourceCommit, code := parseArgs(args, stderr)
	if code != 0 {
		return code
	}
	doc, err := buildCorpusDocument(sourceCommit)
	if err != nil {
		_, _ = fmt.Fprintf(stderr, "export_estimate_corpus: %v\n", err)
		return 2
	}
	raw, err := marshalCanonical(doc)
	if err != nil {
		_, _ = fmt.Fprintf(stderr, "export_estimate_corpus: marshal: %v\n", err)
		return 2
	}
	if outPath == "" {
		return writeStdout(stdout, stderr, raw)
	}
	return writeFile(outPath, raw, len(doc.Vectors), stderr)
}

func parseArgs(args []string, stderr io.Writer) (outPath, sourceCommit string, code int) {
	fs := flag.NewFlagSet("export_estimate_corpus", flag.ContinueOnError)
	fs.SetOutput(stderr)
	out := fs.String("o", "", "write JSON to this path (default: stdout)")
	commit := fs.String("source-commit", "", "measured baseline source commit recorded in corpus provenance (required)")
	if err := fs.Parse(args); err != nil {
		return "", "", 2
	}
	trimmedCommit := strings.TrimSpace(*commit)
	if trimmedCommit == "" {
		_, _ = fmt.Fprintln(stderr, "export_estimate_corpus: -source-commit is required")
		return "", "", 2
	}
	return strings.TrimSpace(*out), trimmedCommit, 0
}

func marshalCanonical(doc corpusDocument) ([]byte, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := jsonEncode(enc, doc); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

func writeStdout(stdout, stderr io.Writer, raw []byte) int {
	n, err := stdout.Write(raw)
	if err != nil {
		_, _ = fmt.Fprintf(stderr, "export_estimate_corpus: stdout write: %v\n", err)
		return 2
	}
	if n != len(raw) {
		_, _ = fmt.Fprintf(stderr, "export_estimate_corpus: short stdout write: %d/%d\n", n, len(raw))
		return 2
	}
	return 0
}

func writeFile(outPath string, raw []byte, sampleCount int, stderr io.Writer) int {
	if err := os.WriteFile(outPath, raw, 0o644); err != nil {
		_, _ = fmt.Fprintf(stderr, "export_estimate_corpus: write %s: %v\n", outPath, err)
		return 2
	}
	_, _ = fmt.Fprintf(stderr, "wrote %s (%d vectors)\n", outPath, sampleCount)
	return 0
}
