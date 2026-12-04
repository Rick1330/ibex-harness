package llm

import (
	"encoding/json"
	"testing"
)

func TestToProviderRequest_mapsFields(t *testing.T) {
	t.Parallel()
	maxTokens := 42
	temp := 0.5
	got := ToProviderRequest(&ChatCompletionRequest{
		Model:       "gpt-4o",
		Stream:      false,
		Temperature: &temp,
		MaxTokens:   &maxTokens,
		Messages:    []Message{{Role: "user", Content: "hi"}},
	})
	if got.Model != "gpt-4o" {
		t.Fatalf("model: %q", got.Model)
	}
	if got.MaxTokens != 42 {
		t.Fatalf("max tokens: %d", got.MaxTokens)
	}
	if got.Stream {
		t.Fatal("stream should be false")
	}
	if len(got.Messages) != 1 {
		t.Fatalf("messages: %+v", got.Messages)
	}
	if got.Messages[0].Content != "hi" {
		t.Fatalf("message content: %q", got.Messages[0].Content)
	}
}

func TestToProviderRequest_nilMaxTokens(t *testing.T) {
	t.Parallel()
	got := ToProviderRequest(&ChatCompletionRequest{Model: "gpt-4o"})
	if got.MaxTokens != 0 {
		t.Fatalf("max tokens: %d", got.MaxTokens)
	}
}

func TestToProviderRequest_ForwardsToolsVerbatim(t *testing.T) {
	t.Parallel()
	parsed := &ChatCompletionRequest{
		Model: "gpt-4o",
		Messages: []Message{{
			Role: "assistant",
			ToolCalls: json.RawMessage(
				`[{"id":"c1","type":"function","function":{"name":"f","arguments":"{}"}}]`),
		}},
		Tools:      json.RawMessage(`[{"type":"function","function":{"name":"f"}}]`),
		ToolChoice: json.RawMessage(`"required"`),
	}
	req := ToProviderRequest(parsed)

	if len(req.Messages) != 1 || len(req.Messages[0].ToolCalls) == 0 {
		t.Fatal("message tool_calls were dropped in conversion")
	}
	got, ok := req.PassthroughFields["tools"]
	if !ok {
		t.Fatal("tools missing from PassthroughFields")
	}
	raw, err := json.Marshal(got)
	if err != nil {
		t.Fatalf("marshal tools: %v", err)
	}
	if string(raw) != `[{"type":"function","function":{"name":"f"}}]` {
		t.Fatalf("tools changed in transit: %s", raw)
	}
	if _, ok := req.PassthroughFields["tool_choice"]; !ok {
		t.Fatal("tool_choice missing from PassthroughFields")
	}
}

func TestToProviderRequest_NoToolsLeavesPassthroughEmpty(t *testing.T) {
	t.Parallel()
	req := ToProviderRequest(&ChatCompletionRequest{
		Model:    "gpt-4o",
		Messages: []Message{{Role: "user", Content: "hi"}},
	})
	if req.PassthroughFields != nil {
		t.Fatalf("PassthroughFields = %v, want nil for a tool-free request", req.PassthroughFields)
	}
}
