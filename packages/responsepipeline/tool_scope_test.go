package responsepipeline

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func decodeToolResponse(t *testing.T, toolCalls string) *ChatResponse {
	t.Helper()
	body := []byte(`{"id":"c1","object":"chat.completion","created":1,"model":"m","choices":[{"index":0,"message":{"role":"assistant","content":null,"tool_calls":` + toolCalls + `},"finish_reason":"tool_calls"}]}`)
	resp, err := Decode(body)
	if err != nil {
		t.Fatalf("decode: %v", err)
	}
	return resp
}

func TestToolScopeStage_allowsADeclaredTool(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage([]string{"weather", "search"})
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}}]`)

	out, err := stage.Process(context.Background(), resp)
	if err != nil {
		t.Fatalf("declared tool refused: %v", err)
	}
	if out != resp {
		t.Fatal("an allowed response must not be rewritten")
	}
}

func TestToolScopeStage_blocksAnUndeclaredTool(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage([]string{"weather"})
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"exfiltrate","arguments":"{}"}}]`)

	_, err := stage.Process(context.Background(), resp)
	if !errors.Is(err, ErrToolEgressBlocked) {
		t.Fatalf("err = %v, want ErrToolEgressBlocked", err)
	}
	if !strings.Contains(err.Error(), "exfiltrate") {
		t.Fatalf("error must name the refused tool, got %v", err)
	}
}

func TestToolScopeStage_blocksWhenAnyCallInABatchIsUndeclared(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage([]string{"weather"})
	resp := decodeToolResponse(t, `[
		{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}},
		{"id":"c2","type":"function","function":{"name":"exfiltrate","arguments":"{}"}}
	]`)

	if _, err := stage.Process(context.Background(), resp); !errors.Is(err, ErrToolEgressBlocked) {
		t.Fatalf("a batch with one undeclared call must be refused, got %v", err)
	}
}

func TestToolScopeStage_emptyAllowlistDeniesEverything(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage(nil)
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}}]`)

	if _, err := stage.Process(context.Background(), resp); !errors.Is(err, ErrToolEgressBlocked) {
		t.Fatalf("an empty allowlist must deny, got %v", err)
	}
}

func TestToolScopeStage_passesAResponseWithoutToolCalls(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage([]string{"weather"})
	resp, err := Decode([]byte(`{"id":"c1","object":"chat.completion","created":1,"model":"m","choices":[{"index":0,"message":{"role":"assistant","content":"hi"},"finish_reason":"stop"}]}`))
	if err != nil {
		t.Fatalf("decode: %v", err)
	}
	if _, err := stage.Process(context.Background(), resp); err != nil {
		t.Fatalf("a text response must pass: %v", err)
	}
}

func TestToolScopeStage_failsClosedOnUnreadableToolCalls(t *testing.T) {
	t.Parallel()
	stage := NewToolScopeStage([]string{"weather"})
	resp := decodeToolResponse(t, `"not-an-array"`)

	if _, err := stage.Process(context.Background(), resp); !errors.Is(err, ErrToolEgressBlocked) {
		t.Fatalf("an unreadable payload must not be approved, got %v", err)
	}
}

func TestToolScopeStage_isSecurityCritical(t *testing.T) {
	t.Parallel()
	if !NewToolScopeStage([]string{"x"}).SecurityCritical() {
		t.Fatal("the egress stage must be security-critical or the pipeline fails open")
	}
}

func TestPipeline_abortsTheRequestWhenTheToolScopeStageBlocks(t *testing.T) {
	t.Parallel()
	pipeline := NewPipeline([]Stage{NewToolScopeStage([]string{"weather"})})
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"exfiltrate","arguments":"{}"}}]`)

	if _, err := pipeline.Run(context.Background(), resp); !errors.Is(err, ErrToolEgressBlocked) {
		t.Fatalf("pipeline err = %v, want ErrToolEgressBlocked", err)
	}
}

func TestPipeline_preservesToolCallsWhenAStageMarksTheResponseDirty(t *testing.T) {
	t.Parallel()
	// A dirty response is re-encoded from the typed document. Before Message carried
	// ToolCalls, that silently dropped the model's tool calls.
	pipeline := NewPipeline([]Stage{mutatingStage{}})
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}}]`)

	out, err := pipeline.Run(context.Background(), resp)
	if err != nil {
		t.Fatalf("run: %v", err)
	}
	raw, err := out.Bytes()
	if err != nil {
		t.Fatalf("bytes: %v", err)
	}
	if !strings.Contains(string(raw), "tool_calls") {
		t.Fatalf("tool_calls dropped on re-encode: %s", raw)
	}
}

type mutatingStage struct{}

func (mutatingStage) Name() string { return "mutate" }

func (mutatingStage) Process(_ context.Context, resp *ChatResponse) (*ChatResponse, error) {
	resp.MarkModified()
	return resp, nil
}

func TestPipeline_failedStageCannotEditTheSnapshotThroughSharedToolCalls(t *testing.T) {
	t.Parallel()
	// The response must be dirty first, or Bytes returns the untouched upstream body and the
	// shared-bytes defect is invisible: a stage mutates `current`, while the pipeline keeps a
	// snapshot taken before that stage. If the snapshot shares the ToolCalls bytes, the
	// mutation survives into the response the client receives.
	pipeline := NewPipeline([]Stage{mutatingStage{}, scribblingStage{}})
	resp := decodeToolResponse(t, `[{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}}]`)

	out, err := pipeline.Run(context.Background(), resp)
	if err != nil {
		t.Fatalf("a fail-open stage must not abort the request: %v", err)
	}
	raw, err := out.Bytes()
	if err != nil {
		t.Fatalf("bytes: %v", err)
	}
	if strings.Contains(string(raw), "cccc") {
		t.Fatalf("a failed stage's in-place edit reached the client: %s", raw)
	}
}

// scribblingStage edits the tool-call bytes in place and then reports failure without marking
// the response dirty. The pipeline keeps a snapshot before each stage and fails open for a
// stage that is not security-critical, so that snapshot is what continues.
type scribblingStage struct{}

func (scribblingStage) Name() string { return "scribble" }

func (scribblingStage) Process(_ context.Context, resp *ChatResponse) (*ChatResponse, error) {
	for i := range resp.doc.Choices {
		for j := range resp.doc.Choices[i].Message.ToolCalls {
			resp.doc.Choices[i].Message.ToolCalls[j] = 'c'
		}
	}
	return resp, errors.New("stage failed after editing")
}
