package openaicompatible

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/provider"
)

func TestMarshalRequest_passthroughAndDenylist(t *testing.T) {
	t.Parallel()
	temp := 0.5
	raw, err := marshalOpenAIRequestBody(provider.Request{
		Model:       "gpt-4o",
		MaxTokens:   100,
		Temperature: &temp,
		Messages:    []provider.Message{{Role: "user", Content: "hi"}},
		PassthroughFields: map[string]any{
			"model": "evil", "top_p": 0.9, "stream": true,
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	body := string(raw)
	if !strings.Contains(body, `"model":"gpt-4o"`) || !strings.Contains(body, `"top_p":0.9`) {
		t.Fatalf("body=%s", body)
	}
	if strings.Contains(body, `"stream":true`) {
		t.Fatal("stream override must be denied")
	}
}

func TestMarshalRequest_forwardsToolDefinitions(t *testing.T) {
	t.Parallel()
	raw, err := marshalOpenAIRequestBody(provider.Request{
		Model:    "gpt-4o",
		Messages: []provider.Message{{Role: "user", Content: "hi"}},
		PassthroughFields: map[string]any{
			"tools":       json.RawMessage(`[{"type":"function","function":{"name":"weather"}}]`),
			"tool_choice": json.RawMessage(`"auto"`),
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if _, ok := out["tools"]; !ok {
		t.Fatal("tools missing from the provider request body")
	}
	if out["tool_choice"] != "auto" {
		t.Fatalf("tool_choice = %v, want auto", out["tool_choice"])
	}
}

func TestMarshalRequest_forwardsMessageToolCalls(t *testing.T) {
	t.Parallel()
	raw, err := marshalOpenAIRequestBody(provider.Request{
		Model: "gpt-4o",
		Messages: []provider.Message{
			{
				Role: "assistant",
				ToolCalls: json.RawMessage(
					`[{"id":"c1","type":"function","function":{"name":"weather","arguments":"{}"}}]`),
			},
			{Role: "tool", Content: "13C", ToolCallID: "c1", Name: "weather"},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	msgs, ok := out["messages"].([]any)
	if !ok || len(msgs) != 2 {
		t.Fatalf("messages = %v", out["messages"])
	}
	first, _ := msgs[0].(map[string]any)
	if _, ok := first["tool_calls"]; !ok {
		t.Fatal("assistant tool_calls missing from the provider request body")
	}
	second, _ := msgs[1].(map[string]any)
	if second["tool_call_id"] != "c1" {
		t.Fatalf("tool_call_id = %v, want c1", second["tool_call_id"])
	}
}
