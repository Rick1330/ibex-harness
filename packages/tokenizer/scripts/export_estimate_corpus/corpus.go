// Package main defines the deterministic P2-17 OpenAI-family token-estimate
// corpus and writes exact counts from the repository's offline Go tokenizer.
package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/tokenizer"
)

const (
	schemaVersion      = 1
	studyName          = "p2-17-openai-token-estimate-accuracy"
	generatorName      = "packages/tokenizer/scripts/export_estimate_corpus"
	canonicalOutput    = "engineering/evidence/p2-17-token-estimate-accuracy/corpus.v1.json"
	tokenizerSourceDoc = "packages/tokenizer exact local tiktoken backends (offline bundled BPE; o200k_base, cl100k_base)"
)

var exactFamilies = []string{
	provider.TokenizerFamilyO200kBase,
	provider.TokenizerFamilyCL100kBase,
}

var openTokenizerRegistry = func() (*tokenizer.Registry, error) {
	return tokenizer.NewLocalRegistry(tokenizer.LocalRegistryConfig{})
}

const (
	asciiProseUnit = "The quick brown fox jumps over the lazy dog. Context assembly must respect every tenant boundary and budget. "
	//nolint:lll // literal corpus payload is intentionally kept as a single deterministic JSON line
	codeJSONUnit = "{\"org_id\":\"org_0001\",\"memory_id\":\"mem_0001\",\"follow_up\":true,\"items\":[{\"kind\":\"fact\",\"score\":0.93,\"tags\":[\"alpha\",\"beta\"]}]}\n"
	cjkUnit      = "记忆系统必须按租户隔离上下文预算，并在打包前保留明确的安全余量。日本語の文脈組み立てはモデルごとの予算を計算します。한국어 메모리 시스템은 테넌트별로 격리되어야 합니다.\n"
	emojiUnit    = "😀🚀🧠🌏🔥✨📦🔒 👩‍👩‍👧‍👦 👍🏽 🇺🇳\n"
)

type vectorSpec struct {
	ID       string
	Category string
	Unit     string
	Repeat   int
}

type vectorExactCounts struct {
	O200kBase  int `json:"o200k_base"`
	CL100kBase int `json:"cl100k_base"`
}

type vectorDoc struct {
	ID          string            `json:"id"`
	Category    string            `json:"category"`
	Unit        string            `json:"unit"`
	Repeat      int               `json:"repeat"`
	CharCount   int               `json:"char_count"`
	ByteCount   int               `json:"byte_count"`
	ExactTokens vectorExactCounts `json:"exact_tokens"`
}

type provenance struct {
	Generator       string   `json:"generator"`
	SourceCommit    string   `json:"source_commit"`
	Command         string   `json:"command"`
	TokenizerSource string   `json:"tokenizer_source"`
	CorpusSHA256    string   `json:"corpus_sha256"`
	SampleCount     int      `json:"sample_count"`
	Categories      []string `json:"categories"`
}

type corpusDocument struct {
	SchemaVersion int         `json:"schema_version"`
	Study         string      `json:"study"`
	Provenance    provenance  `json:"provenance"`
	Vectors       []vectorDoc `json:"vectors"`
}

func builtInVectorSpecs() []vectorSpec {
	return []vectorSpec{
		{ID: "ascii_prose_s1", Category: "ascii_prose", Unit: asciiProseUnit, Repeat: 1},
		{ID: "ascii_prose_m10", Category: "ascii_prose", Unit: asciiProseUnit, Repeat: 10},
		{ID: "ascii_prose_l100", Category: "ascii_prose", Unit: asciiProseUnit, Repeat: 100},
		{ID: "code_json_s1", Category: "code_json_punctuation", Unit: codeJSONUnit, Repeat: 1},
		{ID: "code_json_m10", Category: "code_json_punctuation", Unit: codeJSONUnit, Repeat: 10},
		{ID: "code_json_l50", Category: "code_json_punctuation", Unit: codeJSONUnit, Repeat: 50},
		{ID: "cjk_s1", Category: "cjk_non_ascii", Unit: cjkUnit, Repeat: 1},
		{ID: "cjk_m5", Category: "cjk_non_ascii", Unit: cjkUnit, Repeat: 5},
		{ID: "cjk_l10", Category: "cjk_non_ascii", Unit: cjkUnit, Repeat: 10},
		{ID: "emoji_s1", Category: "emoji", Unit: emojiUnit, Repeat: 1},
		{ID: "emoji_m5", Category: "emoji", Unit: emojiUnit, Repeat: 5},
		{ID: "emoji_l10", Category: "emoji", Unit: emojiUnit, Repeat: 10},
		{ID: "long_near_window_prose_n440", Category: "long_near_window", Unit: asciiProseUnit, Repeat: 440},
		{ID: "long_near_window_prose_n939", Category: "long_near_window", Unit: asciiProseUnit, Repeat: 939},
	}
}

func buildCorpusDocument(sourceCommit string) (corpusDocument, error) {
	specs := builtInVectorSpecs()
	toks, err := openExactTokenizers()
	if err != nil {
		return corpusDocument{}, err
	}
	vectors, err := buildVectors(context.Background(), specs, toks)
	if err != nil {
		return corpusDocument{}, err
	}
	return corpusDocument{
		SchemaVersion: schemaVersion,
		Study:         studyName,
		Provenance:    buildProvenance(sourceCommit, specs, vectors),
		Vectors:       vectors,
	}, nil
}

func openExactTokenizers() (map[string]tokenizer.Tokenizer, error) {
	reg, err := openTokenizerRegistry()
	if err != nil {
		return nil, fmt.Errorf("tokenizer registry: %w", err)
	}
	toks := make(map[string]tokenizer.Tokenizer, len(exactFamilies))
	for _, family := range exactFamilies {
		tok, err := reg.ForFamily(family)
		if err != nil {
			return nil, fmt.Errorf("family %s: %w", family, err)
		}
		est, ok := tok.(tokenizer.Estimator)
		if !ok || est.IsEstimate() {
			return nil, fmt.Errorf("family %s does not expose an exact tokenizer", family)
		}
		toks[family] = tok
	}
	return toks, nil
}

func buildVectors(ctx context.Context, specs []vectorSpec, toks map[string]tokenizer.Tokenizer) ([]vectorDoc, error) {
	out := make([]vectorDoc, 0, len(specs))
	seen := make(map[string]struct{}, len(specs))
	for _, spec := range specs {
		if err := validateVectorSpec(spec, seen); err != nil {
			return nil, err
		}
		text := strings.Repeat(spec.Unit, spec.Repeat)
		counts, err := countExactTokens(ctx, text, toks)
		if err != nil {
			return nil, fmt.Errorf("vector %s: %w", spec.ID, err)
		}
		out = append(out, vectorDoc{
			ID:          spec.ID,
			Category:    spec.Category,
			Unit:        spec.Unit,
			Repeat:      spec.Repeat,
			CharCount:   utf8.RuneCountInString(text),
			ByteCount:   len(text),
			ExactTokens: counts,
		})
	}
	return out, nil
}

func validateVectorSpec(spec vectorSpec, seen map[string]struct{}) error {
	if err := validateVectorFields(spec); err != nil {
		return err
	}
	if _, dup := seen[spec.ID]; dup {
		return fmt.Errorf("duplicate vector id %q", spec.ID)
	}
	seen[spec.ID] = struct{}{}
	return nil
}

func validateVectorFields(spec vectorSpec) error {
	if strings.TrimSpace(spec.ID) == "" {
		return fmt.Errorf("vector id is required")
	}
	if strings.TrimSpace(spec.Category) == "" {
		return fmt.Errorf("vector %s category is required", spec.ID)
	}
	if spec.Unit == "" {
		return fmt.Errorf("vector %s unit is required", spec.ID)
	}
	if spec.Repeat <= 0 {
		return fmt.Errorf("vector %s repeat must be positive", spec.ID)
	}
	return nil
}

func countExactTokens(ctx context.Context, text string, toks map[string]tokenizer.Tokenizer) (vectorExactCounts, error) {
	var counts vectorExactCounts
	for _, family := range exactFamilies {
		n, err := toks[family].Count(ctx, text)
		if err != nil {
			return vectorExactCounts{}, fmt.Errorf("count %s: %w", family, err)
		}
		switch family {
		case provider.TokenizerFamilyO200kBase:
			counts.O200kBase = n
		case provider.TokenizerFamilyCL100kBase:
			counts.CL100kBase = n
		}
	}
	return counts, nil
}

func buildProvenance(sourceCommit string, specs []vectorSpec, vectors []vectorDoc) provenance {
	return provenance{
		Generator:       generatorName,
		SourceCommit:    sourceCommit,
		Command:         fmt.Sprintf("go run ./%s -o %s -source-commit %s", generatorName, canonicalOutput, sourceCommit),
		TokenizerSource: tokenizerSourceDoc,
		CorpusSHA256:    corpusHash(vectors),
		SampleCount:     len(vectors),
		Categories:      distinctCategories(specs),
	}
}

func distinctCategories(specs []vectorSpec) []string {
	seen := make(map[string]struct{}, len(specs))
	categories := make([]string, 0, len(specs))
	for _, spec := range specs {
		if _, ok := seen[spec.Category]; ok {
			continue
		}
		seen[spec.Category] = struct{}{}
		categories = append(categories, spec.Category)
	}
	sort.Strings(categories)
	return categories
}

// corpusHash is the canonical SHA-256 content digest over every vector field
// (id, category, unit, repeat, char_count, byte_count, and both exact counts)
// in committed order, separated by newlines. It is not the SHA-256 of the JSON
// file bytes. The Python regression test recomputes the same digest from the
// committed corpus file.
func corpusHash(vectors []vectorDoc) string {
	h := sha256.New()
	for _, v := range vectors {
		_, _ = fmt.Fprintf(
			h,
			"%s\n%s\n%s\n%d\n%d\n%d\n%d\n%d\n",
			v.ID,
			v.Category,
			v.Unit,
			v.Repeat,
			v.CharCount,
			v.ByteCount,
			v.ExactTokens.O200kBase,
			v.ExactTokens.CL100kBase,
		)
	}
	return hex.EncodeToString(h.Sum(nil))
}
