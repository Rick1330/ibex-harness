package responsepipeline

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

// ErrToolEgressBlocked reports that a response asked for a tool the policy does not permit.
// The stage is security-critical, so the pipeline aborts the request instead of forwarding a
// tool call the operator never allowed.
var ErrToolEgressBlocked = errors.New("tool egress blocked")

// ToolScopeStage enforces a static allowlist of tool names on non-streaming responses.
//
// This is the wholesale half of ADR-0099: a tool that is not declared receives nothing, and a
// response that calls it is refused. It needs no memory labels and no matching, because it
// never inspects arguments -- it decides whether the tool may be called at all. The
// memory-aware check is a later stage that reuses this one's wiring.
//
// An empty allowlist denies every tool call. The stage is only installed when the operator
// selects allowlist mode, and configuration rejects that mode without a list, so an empty
// allowlist here means a bug rather than a default.
type ToolScopeStage struct {
	allowed map[string]struct{}
}

// NewToolScopeStage builds the stage from a list of permitted tool names.
func NewToolScopeStage(names []string) ToolScopeStage {
	allowed := make(map[string]struct{}, len(names))
	for _, name := range names {
		if trimmed := strings.TrimSpace(name); trimmed != "" {
			allowed[trimmed] = struct{}{}
		}
	}
	return ToolScopeStage{allowed: allowed}
}

// Name identifies the stage in pipeline metrics and logs.
func (ToolScopeStage) Name() string { return "tool-scope" }

// SecurityCritical makes a stage error abort the request. Without this method the pipeline
// fails open with the unchanged response, which for an egress check is no check at all.
func (ToolScopeStage) SecurityCritical() bool { return true }

type toolCall struct {
	Function struct {
		Name string `json:"name"`
	} `json:"function"`
}

// Process refuses a response that calls a tool outside the allowlist. It never mutates the
// response, so an allowed response keeps its upstream bytes.
func (s ToolScopeStage) Process(_ context.Context, resp *ChatResponse) (*ChatResponse, error) {
	if resp == nil {
		return nil, nil
	}
	for _, choice := range resp.Doc().Choices {
		if err := s.check(choice.Message.ToolCalls); err != nil {
			return nil, err
		}
	}
	return resp, nil
}

// check refuses one choice's tool calls. Split from Process to keep that function under the
// repository's cognitive-complexity gate.
func (s ToolScopeStage) check(raw json.RawMessage) error {
	if len(raw) == 0 {
		return nil
	}
	var calls []toolCall
	if err := json.Unmarshal(raw, &calls); err != nil {
		// A payload the stage cannot read is not a payload it can approve.
		return fmt.Errorf("%w: unreadable tool_calls: %v", ErrToolEgressBlocked, err)
	}
	for _, call := range calls {
		name := strings.TrimSpace(call.Function.Name)
		if name == "" {
			return fmt.Errorf("%w: tool call without a function name", ErrToolEgressBlocked)
		}
		if _, ok := s.allowed[name]; !ok {
			return fmt.Errorf("%w: %s", ErrToolEgressBlocked, name)
		}
	}
	return nil
}
