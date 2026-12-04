package llm

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

// ErrInvalidJSON indicates the request body is not valid OpenAI-shaped JSON.
var ErrInvalidJSON = errors.New("invalid json")

// Message is one chat message (content is never logged).
//
// ToolCalls, ToolCallID and Name carry OpenAI's tool-calling fields verbatim. They are
// raw JSON because the proxy forwards them to the provider rather than interpreting them;
// the shape belongs to the provider contract, not to this package.
type Message struct {
	Role       string
	Content    string
	ToolCalls  json.RawMessage
	ToolCallID string
	Name       string
}

// ChatCompletionRequest is the normalized OpenAI-compatible chat body (minimal subset).
type ChatCompletionRequest struct {
	Model       string
	Messages    []Message
	Stream      bool
	Temperature *float64
	MaxTokens   *int
	// Tools and ToolChoice are forwarded verbatim. Until this field existed the parser
	// dropped them, so a client could declare tools and the model would never see them.
	Tools      json.RawMessage
	ToolChoice json.RawMessage
}

type wireRequest struct {
	Model       string          `json:"model"`
	Messages    json.RawMessage `json:"messages"`
	Stream      *bool           `json:"stream"`
	Temperature *float64        `json:"temperature"`
	MaxTokens   *int            `json:"max_tokens"`
	Tools       json.RawMessage `json:"tools"`
	ToolChoice  json.RawMessage `json:"tool_choice"`
}

type wireMessage struct {
	Role       string          `json:"role"`
	Content    string          `json:"content"`
	ToolCalls  json.RawMessage `json:"tool_calls"`
	ToolCallID string          `json:"tool_call_id"`
	Name       string          `json:"name"`
}

// ParseChatCompletionRequest decodes an OpenAI-compatible chat completion body.
// Unknown top-level fields are ignored. Semantic validation is deferred to milestone 1.2.3.
func ParseChatCompletionRequest(r io.Reader) (*ChatCompletionRequest, error) {
	dec := json.NewDecoder(r)
	var wire wireRequest
	if err := dec.Decode(&wire); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrInvalidJSON, err)
	}
	if err := dec.Decode(&struct{}{}); err != io.EOF {
		if err == nil {
			return nil, fmt.Errorf("%w: trailing data", ErrInvalidJSON)
		}
		return nil, fmt.Errorf("%w: %v", ErrInvalidJSON, err)
	}

	out := &ChatCompletionRequest{
		Model:       wire.Model,
		Stream:      wire.Stream != nil && *wire.Stream,
		Temperature: wire.Temperature,
		MaxTokens:   wire.MaxTokens,
		Tools:       wire.Tools,
		ToolChoice:  wire.ToolChoice,
	}

	msgs, err := parseWireMessages(wire.Messages)
	if err != nil {
		return nil, err
	}
	out.Messages = msgs
	return out, nil
}

// parseWireMessages decodes the messages array, keeping each message's tool-calling
// fields intact. Split out of ParseChatCompletionRequest to keep that function's
// cognitive complexity under the repository's gate.
func parseWireMessages(raw json.RawMessage) ([]Message, error) {
	if len(raw) == 0 {
		return nil, nil
	}
	if raw[0] != '[' {
		return nil, fmt.Errorf("%w: messages must be a JSON array", ErrInvalidJSON)
	}
	var rawMsgs []json.RawMessage
	if err := json.Unmarshal(raw, &rawMsgs); err != nil {
		return nil, fmt.Errorf("%w: messages must be a JSON array", ErrInvalidJSON)
	}
	out := make([]Message, 0, len(rawMsgs))
	for i, item := range rawMsgs {
		if len(item) == 0 || item[0] != '{' {
			return nil, fmt.Errorf("%w: messages[%d] must be an object", ErrInvalidJSON, i)
		}
		var wm wireMessage
		if err := json.Unmarshal(item, &wm); err != nil {
			return nil, fmt.Errorf("%w: messages[%d]: %v", ErrInvalidJSON, i, err)
		}
		out = append(out, Message(wm))
	}
	return out, nil
}
