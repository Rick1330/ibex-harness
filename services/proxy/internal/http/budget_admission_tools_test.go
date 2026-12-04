package http

import (
	"encoding/json"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/provider"
)

func TestUnit_EstimateInputTokens_countsTools(t *testing.T) {
	t.Parallel()
	tools := json.RawMessage(`{"type":"function","function":{"name":"weather"}}`)
	withTools := estimateInputTokens([]provider.Message{{Role: "user"}}, tools)
	without := estimateInputTokens([]provider.Message{{Role: "user"}}, nil)
	if withTools <= without {
		t.Fatalf("tool schema not counted: with=%d without=%d", withTools, without)
	}
}

func TestUnit_EstimateInputTokens_countsAssistantToolCalls(t *testing.T) {
	t.Parallel()
	call := json.RawMessage(`[{"id":"c1","type":"function","function":{"name":"f","arguments":"{}"}}]`)
	with := estimateInputTokens([]provider.Message{{Role: "assistant", ToolCalls: call}}, nil)
	without := estimateInputTokens([]provider.Message{{Role: "assistant"}}, nil)
	if with <= without {
		t.Fatalf("assistant tool_calls not counted: with=%d without=%d", with, without)
	}
}
