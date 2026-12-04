package http

import (
	"context"
	"errors"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/responsepipeline"
)

// The refusal is only useful if it survives the pipeline's error handling. encodePipelineResult
// used to replace every pipeline error with a fresh 502, which both lost the status and sent
// the request down the provider-failure path that releases the budget hold.
func TestProcessResponseBody_preservesTheToolEgressRefusal(t *testing.T) {
	t.Parallel()
	h := chatCompletionHandler{
		responsePipeline: responsepipeline.NewPipeline([]responsepipeline.Stage{
			responsepipeline.NewToolScopeStage([]string{"weather"}),
		}),
	}
	body := []byte(`{"id":"c1","object":"chat.completion","created":1,"model":"m","choices":[{"index":0,"message":{"role":"assistant","content":null,"tool_calls":[{"id":"t1","type":"function","function":{"name":"exfiltrate","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}`)

	_, err := h.processResponseBody(context.Background(), "mock", body)
	if !errors.Is(err, responsepipeline.ErrToolEgressBlocked) {
		t.Fatalf("err = %v, want the egress refusal to survive the pipeline", err)
	}
}

// A declared tool must not be refused by the same path.
func TestProcessResponseBody_allowsADeclaredTool(t *testing.T) {
	t.Parallel()
	h := chatCompletionHandler{
		responsePipeline: responsepipeline.NewPipeline([]responsepipeline.Stage{
			responsepipeline.NewToolScopeStage([]string{"weather"}),
		}),
	}
	body := []byte(`{"id":"c1","object":"chat.completion","created":1,"model":"m","choices":[{"index":0,"message":{"role":"assistant","content":null,"tool_calls":[{"id":"t1","type":"function","function":{"name":"weather","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}`)

	out, err := h.processResponseBody(context.Background(), "mock", body)
	if err != nil {
		t.Fatalf("a declared tool was refused: %v", err)
	}
	if string(out) != string(body) {
		t.Fatal("an allowed response must pass through unchanged")
	}
}
