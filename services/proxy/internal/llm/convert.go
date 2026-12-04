package llm

import "github.com/Rick1330/ibex-harness/packages/provider"

// ToProviderRequest converts a parsed chat body to the provider-neutral request shape.
func ToProviderRequest(parsed *ChatCompletionRequest) provider.Request {
	if parsed == nil {
		return provider.Request{}
	}
	out := provider.Request{
		Model:       parsed.Model,
		Stream:      parsed.Stream,
		Temperature: parsed.Temperature,
	}
	if parsed.MaxTokens != nil {
		out.MaxTokens = *parsed.MaxTokens
	}
	out.Messages = make([]provider.Message, len(parsed.Messages))
	for i, msg := range parsed.Messages {
		out.Messages[i] = provider.Message{
			Role:       msg.Role,
			Content:    msg.Content,
			ToolCalls:  msg.ToolCalls,
			ToolCallID: msg.ToolCallID,
			Name:       msg.Name,
		}
	}
	// tools and tool_choice travel on PassthroughFields because their shape is the
	// provider's, not this package's: a typed struct here would have to be updated for
	// every provider dialect. json.RawMessage marshals back verbatim.
	if len(parsed.Tools) > 0 || len(parsed.ToolChoice) > 0 {
		out.PassthroughFields = make(map[string]any, 2)
		if len(parsed.Tools) > 0 {
			out.PassthroughFields["tools"] = parsed.Tools
		}
		if len(parsed.ToolChoice) > 0 {
			out.PassthroughFields["tool_choice"] = parsed.ToolChoice
		}
	}
	return out
}
