package http

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"unicode/utf8"
)

// The committed P2-17 corpus records exact offline tokenizer counts for text
// shapes the estimate has to survive. These tests measure the proxy's own
// budget-admission heuristic (max(runes, bytes/4)) against them. They do not
// change admission behaviour: the heuristic's error is a recorded fact for the
// open P2-17 proxy residual and the owner's decision.
const (
	corpusRelativePath = "engineering/evidence/p2-17-token-estimate-accuracy/corpus.v1.json"
	// corpusExpectedSHA256 pins the committed corpus provenance.
	corpusExpectedSHA256 = "30cfd4057130df4f838b92778cc8729c9fc829abc701bc00f36eb7dc4dc251dd"
	// heuristicWorstUnderRatio is the smallest heuristic/exact ratio measured
	// across the corpus and every tokenizer family (emoji, cl100k_base:
	// 230/510 = 0.4509...). A lower value means a denser undercount than
	// recorded and fails the test.
	heuristicWorstUnderRatio = 0.450
	// heuristicWorstOverRatio is the largest heuristic/exact ratio measured
	// across the corpus and every tokenizer family (long near-window prose:
	// 102351/18781 = 5.4497...). A higher value means more over-reservation
	// than recorded.
	heuristicWorstOverRatio = 5.451
)

type corpusVector struct {
	ID          string         `json:"id"`
	Category    string         `json:"category"`
	Unit        string         `json:"unit"`
	Repeat      int            `json:"repeat"`
	CharCount   int            `json:"char_count"`
	ByteCount   int            `json:"byte_count"`
	ExactTokens map[string]int `json:"exact_tokens"`
}

type corpusFile struct {
	Vectors []corpusVector `json:"vectors"`
}

func corpusContentDigest(vectors []corpusVector) string {
	digest := sha256.New()
	for _, v := range vectors {
		// hash.Hash writes never fail.
		_, _ = fmt.Fprintf(
			digest,
			"%s\n%s\n%s\n%d\n%d\n%d\n%d\n%d\n",
			v.ID,
			v.Category,
			v.Unit,
			v.Repeat,
			v.CharCount,
			v.ByteCount,
			v.ExactTokens["o200k_base"],
			v.ExactTokens["cl100k_base"],
		)
	}
	return hex.EncodeToString(digest.Sum(nil))
}

func loadCorpus(t *testing.T) corpusFile {
	t.Helper()
	path := filepath.Join("..", "..", "..", "..", filepath.FromSlash(corpusRelativePath))
	// nosemgrep: go_filesystem_rule-fileread -- fixed repository-relative path built from corpusRelativePath; no user input.
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read corpus: %v", err)
	}
	var corpus corpusFile
	if err := json.Unmarshal(raw, &corpus); err != nil {
		t.Fatalf("parse corpus: %v", err)
	}
	if len(corpus.Vectors) == 0 {
		t.Fatal("corpus has no vectors")
	}
	// The provenance digest is a canonical content digest over the vector
	// fields, not the SHA-256 of the JSON file bytes.
	if got := corpusContentDigest(corpus.Vectors); got != corpusExpectedSHA256 {
		t.Fatalf("corpus content digest = %s want %s", got, corpusExpectedSHA256)
	}
	return corpus
}

func vectorText(v corpusVector) string {
	return strings.Repeat(v.Unit, v.Repeat)
}

func measureRatios(t *testing.T, v corpusVector) []float64 {
	t.Helper()
	text := vectorText(v)
	if utf8.RuneCountInString(text) != v.CharCount || len(text) != v.ByteCount {
		t.Fatalf("%s: corpus counts disagree with the unit text", v.ID)
	}
	heuristic := float64(messageTokenHeuristic(text))
	ratios := make([]float64, 0, len(v.ExactTokens))
	for family, tokens := range v.ExactTokens {
		ratio := heuristic / float64(tokens)
		t.Logf("%s category=%s family=%s heuristic=%.0f exact=%d ratio=%.3f",
			v.ID, v.Category, family, heuristic, tokens, ratio)
		ratios = append(ratios, ratio)
	}
	return ratios
}

func ratioBounds(t *testing.T, corpus corpusFile) (float64, float64) {
	t.Helper()
	lowest, highest := 0.0, 0.0
	for _, v := range corpus.Vectors {
		for _, ratio := range measureRatios(t, v) {
			if lowest == 0.0 || ratio < lowest {
				lowest = ratio
			}
			if ratio > highest {
				highest = ratio
			}
		}
	}
	return lowest, highest
}

func TestUnit_BudgetAdmissionHeuristicAgainstP217Corpus(t *testing.T) {
	t.Parallel()
	lowest, highest := ratioBounds(t, loadCorpus(t))
	if lowest < heuristicWorstUnderRatio {
		t.Fatalf("heuristic/exact ratio %.3f is below the recorded undercount bound %.3f; "+
			"the admission estimate got less conservative", lowest, heuristicWorstUnderRatio)
	}
	if highest > heuristicWorstOverRatio {
		t.Fatalf("heuristic/exact ratio %.3f exceeds the recorded over-reservation bound %.3f; "+
			"the admission estimate got more conservative", highest, heuristicWorstOverRatio)
	}
}
