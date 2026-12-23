package main

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"unicode/utf8"

	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/tokenizer"
)

func TestUnit_BuildCorpusDocument_HeaderAndProvenance(t *testing.T) {
	doc, err := buildCorpusDocument("0123456789abcdef0123456789abcdef01234567")
	if err != nil {
		t.Fatal(err)
	}
	if doc.SchemaVersion != schemaVersion || doc.Study != studyName {
		t.Fatalf("header=%+v", doc)
	}
	if doc.Provenance.Generator != generatorName {
		t.Fatalf("generator=%q", doc.Provenance.Generator)
	}
	if doc.Provenance.SampleCount != len(doc.Vectors) {
		t.Fatalf("sample_count=%d vectors=%d", doc.Provenance.SampleCount, len(doc.Vectors))
	}
	if len(doc.Provenance.CorpusSHA256) != 64 {
		t.Fatalf("corpus hash=%q", doc.Provenance.CorpusSHA256)
	}
	wantCategories := []string{"ascii_prose", "cjk_non_ascii", "code_json_punctuation", "emoji", "long_near_window"}
	if !reflect.DeepEqual(doc.Provenance.Categories, wantCategories) {
		t.Fatalf("categories=%v want=%v", doc.Provenance.Categories, wantCategories)
	}
}

func TestUnit_BuildCorpusDocument_ExactCounts(t *testing.T) {
	doc, err := buildCorpusDocument("0123456789abcdef0123456789abcdef01234567")
	if err != nil {
		t.Fatal(err)
	}
	byID := make(map[string]vectorDoc, len(doc.Vectors))
	for _, v := range doc.Vectors {
		byID[v.ID] = v
	}
	wantCounts := map[string]vectorExactCounts{
		"ascii_prose_s1": {O200kBase: 21, CL100kBase: 21},
		"code_json_s1":   {O200kBase: 43, CL100kBase: 41},
		"cjk_s1":         {O200kBase: 66, CL100kBase: 97},
		"emoji_s1":       {O200kBase: 33, CL100kBase: 51},
	}
	for id, want := range wantCounts {
		if got := byID[id].ExactTokens; got != want {
			t.Fatalf("%s exact=%+v want=%+v", id, got, want)
		}
	}
}

func TestUnit_BuildCorpusDocument_LongVectorBounds(t *testing.T) {
	doc, err := buildCorpusDocument("0123456789abcdef0123456789abcdef01234567")
	if err != nil {
		t.Fatal(err)
	}
	byID := make(map[string]vectorDoc, len(doc.Vectors))
	for _, v := range doc.Vectors {
		byID[v.ID] = v
	}
	shorter := byID["long_near_window_prose_n440"]
	longer := byID["long_near_window_prose_n939"]
	if longer.ByteCount <= 0 {
		t.Fatalf("long vector bytes=%d", longer.ByteCount)
	}
	if longer.ByteCount > tokenizer.MaxCountTextBytes {
		t.Fatalf("long vector bytes=%d cap=%d", longer.ByteCount, tokenizer.MaxCountTextBytes)
	}
	if longer.ByteCount <= shorter.ByteCount {
		t.Fatalf("long vectors not increasing: shorter=%d longer=%d", shorter.ByteCount, longer.ByteCount)
	}
}

func TestUnit_ValidateVectorSpecRejectsInvalid(t *testing.T) {
	cases := []struct {
		name     string
		spec     vectorSpec
		existing string
	}{
		{name: "empty_id", spec: vectorSpec{ID: " ", Category: "c", Unit: "u", Repeat: 1}},
		{name: "empty_category", spec: vectorSpec{ID: "id", Category: " ", Unit: "u", Repeat: 1}},
		{name: "empty_unit", spec: vectorSpec{ID: "id", Category: "c", Unit: "", Repeat: 1}},
		{name: "nonpositive_repeat", spec: vectorSpec{ID: "id", Category: "c", Unit: "u", Repeat: 0}},
		{
			name:     "duplicate_id",
			spec:     vectorSpec{ID: "dup", Category: "c", Unit: "u", Repeat: 1},
			existing: "dup",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			seen := make(map[string]struct{})
			if tc.existing != "" {
				seen[tc.existing] = struct{}{}
			}
			if err := validateVectorSpec(tc.spec, seen); err == nil {
				t.Fatal("expected validation error")
			}
		})
	}
}

func TestUnit_BuildCorpusDocument_Deterministic(t *testing.T) {
	first, err := buildCorpusDocument("abc")
	if err != nil {
		t.Fatal(err)
	}
	second, err := buildCorpusDocument("abc")
	if err != nil {
		t.Fatal(err)
	}
	if first.Provenance.CorpusSHA256 != second.Provenance.CorpusSHA256 {
		t.Fatalf("hash changed: %s != %s", first.Provenance.CorpusSHA256, second.Provenance.CorpusSHA256)
	}
	if !reflect.DeepEqual(first.Vectors, second.Vectors) {
		t.Fatal("vectors are not deterministic")
	}
}

func TestUnit_CommittedCorpusMatchesGenerator(t *testing.T) {
	path := filepath.Join("..", "..", "..", "..", canonicalOutput)
	// nosemgrep: go_filesystem_rule-fileread -- fixed repository-relative path built from canonicalOutput; no user input.
	committed, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read committed corpus: %v", err)
	}
	var doc corpusDocument
	if err := json.Unmarshal(committed, &doc); err != nil {
		t.Fatalf("unmarshal committed corpus: %v", err)
	}
	if doc.Provenance.SourceCommit != "d906966b397adb01768f3719dc40cbb3d3bac2b7" {
		t.Fatalf("committed corpus source_commit=%q", doc.Provenance.SourceCommit)
	}
	fresh, err := buildCorpusDocument(doc.Provenance.SourceCommit)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := marshalCanonical(fresh)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(committed, raw) {
		t.Fatalf("committed corpus is stale; regenerate with: %s", fresh.Provenance.Command)
	}
}

func TestUnit_ParseArgsRejectsInvalid(t *testing.T) {
	var stderr bytes.Buffer
	if _, _, code := parseArgs(nil, &stderr); code != 2 {
		t.Fatalf("missing source commit exit=%d want 2", code)
	}
	if _, _, code := parseArgs([]string{"-bogus"}, &stderr); code != 2 {
		t.Fatalf("unknown flag exit=%d want 2", code)
	}
}

func TestUnit_ParseArgsValid(t *testing.T) {
	var stderr bytes.Buffer
	out, commit, code := parseArgs([]string{"-o", "x.json", "-source-commit", "abc"}, &stderr)
	if code != 0 {
		t.Fatalf("code=%d want 0", code)
	}
	if out != "x.json" {
		t.Fatalf("out=%q want x.json", out)
	}
	if commit != "abc" {
		t.Fatalf("commit=%q want abc", commit)
	}
}

func TestUnit_RunWritesFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "corpus.json")
	var stdout, stderr bytes.Buffer
	if code := run([]string{"-o", path, "-source-commit", "abc"}, &stdout, &stderr); code != 0 {
		t.Fatalf("run -o exit=%d stderr=%s", code, stderr.String())
	}
	// nosemgrep: go_filesystem_rule-fileread -- path is created under t.TempDir() by this test; no user input.
	got, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read output: %v", err)
	}
	if want := canonicalCorpus(t, "abc"); !bytes.Equal(got, want) {
		t.Fatal("file output differs from canonical corpus")
	}
}

func TestUnit_RunWritesStdout(t *testing.T) {
	var stdout, stderr bytes.Buffer
	if code := run([]string{"-source-commit", "abc"}, &stdout, &stderr); code != 0 {
		t.Fatalf("stdout run exit=%d stderr=%s", code, stderr.String())
	}
	if want := canonicalCorpus(t, "abc"); !bytes.Equal(stdout.Bytes(), want) {
		t.Fatal("stdout output differs from canonical corpus")
	}
}

func canonicalCorpus(t *testing.T, sourceCommit string) []byte {
	t.Helper()
	doc, err := buildCorpusDocument(sourceCommit)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := marshalCanonical(doc)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func TestUnit_BreakEvenCJKBoundariesMatchDocumentedLimits(t *testing.T) {
	toks, err := openExactTokenizers()
	if err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		name      string
		family    string
		repeat    int
		wantExact int
		wantUnder int
	}{
		{"cl100k_base 11 repeats", provider.TokenizerFamilyCL100kBase, 11, 1067, 825},
		{"o200k_base 59 repeats", provider.TokenizerFamilyO200kBase, 59, 3894, 2596},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			text := strings.Repeat(cjkUnit, tc.repeat)
			exact, err := toks[tc.family].Count(context.Background(), text)
			if err != nil {
				t.Fatal(err)
			}
			estimated := (utf8.RuneCountInString(text) + 3) / 4
			if exact != tc.wantExact {
				t.Fatalf("exact=%d want=%d", exact, tc.wantExact)
			}
			if undercount := exact - estimated; undercount != tc.wantUnder {
				t.Fatalf("undercount=%d want=%d", undercount, tc.wantUnder)
			}
		})
	}
}

func TestUnit_RunRejectsBadOutputPath(t *testing.T) {
	var stdout, stderr bytes.Buffer
	path := filepath.Join(t.TempDir(), "missing", "corpus.json")
	if code := run([]string{"-o", path, "-source-commit", "abc"}, &stdout, &stderr); code != 2 {
		t.Fatalf("bad output path exit=%d want 2", code)
	}
}
