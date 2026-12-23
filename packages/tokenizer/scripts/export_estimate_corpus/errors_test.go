package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/tokenizer"
)

type fakeTokenizer struct {
	family   string
	estimate bool
	countErr error
}

func (f fakeTokenizer) Family() string { return f.family }

func (f fakeTokenizer) IsEstimate() bool { return f.estimate }

func (f fakeTokenizer) Count(context.Context, string) (int, error) {
	if f.countErr != nil {
		return 0, f.countErr
	}
	return 1, nil
}

func registryWith(fake tokenizer.Tokenizer) *tokenizer.Registry {
	reg, err := tokenizer.NewRegistry(map[string]tokenizer.Tokenizer{fake.Family(): fake})
	if err != nil {
		panic(err)
	}
	return reg
}

func TestUnit_OpenExactTokenizers_RejectsRegistryError(t *testing.T) {
	prev := openTokenizerRegistry
	t.Cleanup(func() { openTokenizerRegistry = prev })
	openTokenizerRegistry = func() (*tokenizer.Registry, error) {
		return nil, errors.New("registry boom")
	}
	if _, err := openExactTokenizers(); err == nil {
		t.Fatal("expected registry error")
	}
}

func TestUnit_OpenExactTokenizers_RejectsMissingFamily(t *testing.T) {
	prev := openTokenizerRegistry
	t.Cleanup(func() { openTokenizerRegistry = prev })
	empty, err := tokenizer.NewRegistry(map[string]tokenizer.Tokenizer{})
	if err != nil {
		t.Fatal(err)
	}
	openTokenizerRegistry = func() (*tokenizer.Registry, error) { return empty, nil }
	if _, err := openExactTokenizers(); err == nil {
		t.Fatal("expected missing family error")
	}
}

func TestUnit_OpenExactTokenizers_RejectsEstimateBackend(t *testing.T) {
	prev := openTokenizerRegistry
	t.Cleanup(func() { openTokenizerRegistry = prev })
	openTokenizerRegistry = func() (*tokenizer.Registry, error) {
		fake := fakeTokenizer{family: provider.TokenizerFamilyO200kBase, estimate: true}
		return registryWith(fake), nil
	}
	if _, err := openExactTokenizers(); err == nil {
		t.Fatal("expected non-exact tokenizer error")
	}
}

func TestUnit_BuildCorpusDocument_RejectsCountError(t *testing.T) {
	prev := openTokenizerRegistry
	t.Cleanup(func() { openTokenizerRegistry = prev })
	openTokenizerRegistry = func() (*tokenizer.Registry, error) {
		reg, err := tokenizer.NewRegistry(map[string]tokenizer.Tokenizer{
			provider.TokenizerFamilyO200kBase: fakeTokenizer{
				family: provider.TokenizerFamilyO200kBase, countErr: errors.New("count boom"),
			},
			provider.TokenizerFamilyCL100kBase: fakeTokenizer{
				family: provider.TokenizerFamilyCL100kBase, countErr: errors.New("count boom"),
			},
		})
		if err != nil {
			return nil, err
		}
		return reg, nil
	}
	if _, err := buildCorpusDocument("abc"); err == nil {
		t.Fatal("expected count error")
	}
}

func assertRunFailure(t *testing.T, args []string) {
	t.Helper()
	var stdout, stderr bytes.Buffer
	if code := run(args, &stdout, &stderr); code != 2 {
		t.Fatalf("exit=%d want 2 stderr=%s", code, stderr.String())
	}
}

func TestUnit_Run_PropagatesCorpusError(t *testing.T) {
	prev := openTokenizerRegistry
	t.Cleanup(func() { openTokenizerRegistry = prev })
	openTokenizerRegistry = func() (*tokenizer.Registry, error) {
		return nil, errors.New("registry boom")
	}
	assertRunFailure(t, []string{"-source-commit", "abc"})
}

func TestUnit_Run_PropagatesMarshalError(t *testing.T) {
	prev := jsonEncode
	t.Cleanup(func() { jsonEncode = prev })
	jsonEncode = func(*json.Encoder, any) error { return errors.New("encode boom") }
	assertRunFailure(t, []string{"-source-commit", "abc"})
}

func TestUnit_BuildVectors_RejectsInvalidSpec(t *testing.T) {
	specs := []vectorSpec{{ID: "", Category: "c", Unit: "u", Repeat: 1}}
	if _, err := buildVectors(context.Background(), specs, nil); err == nil {
		t.Fatal("expected validation error")
	}
}
