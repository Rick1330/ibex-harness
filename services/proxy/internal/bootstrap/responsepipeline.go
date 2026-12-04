package bootstrap

import (
	"context"

	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/responsepipeline"
)

type proxyStageLogger struct {
	log *logger.Logger
}

func (p proxyStageLogger) WarnStageError(ctx context.Context, stage string, _ error) {
	if p.log == nil {
		return
	}
	p.log.WarnCtx(ctx, "response pipeline stage failed; fail-open",
		"stage", stage,
		"error_class", "stage_error",
	)
}

type proxyPipelineObserver struct {
	reg *metrics.ProxyRegistry
}

func (o proxyPipelineObserver) ObserveStageDuration(stage, result string, seconds float64) {
	if o.reg == nil {
		return
	}
	o.reg.ObserveResponsePipelineStageDuration(stage, result, seconds)
}

func (o proxyPipelineObserver) IncStageFailOpen(stage string) {
	if o.reg == nil {
		return
	}
	o.reg.IncResponsePipelineStageFailOpen(stage)
}

// responsePipelineWiring is the set of switches that decide which stages are installed.
// Grouped rather than passed positionally: five boolean-ish arguments at a call site are
// unreadable, and CodeScene caps the count at four.
type responsePipelineWiring struct {
	log           *logger.Logger
	reg           *metrics.ProxyRegistry
	embedMetadata bool
	toolEgress    string
	toolAllowlist []string
}

func buildResponsePipeline(w responsePipelineWiring) *responsepipeline.Pipeline {
	log, reg, embedMetadata := w.log, w.reg, w.embedMetadata
	toolEgress, toolAllowlist := w.toolEgress, w.toolAllowlist
	opts := []responsepipeline.PipelineOption{
		responsepipeline.WithStageLogger(proxyStageLogger{log: log}),
	}
	if reg != nil {
		opts = append(opts, responsepipeline.WithPipelineObserver(proxyPipelineObserver{reg: reg}))
	}
	stages := []responsepipeline.Stage{responsepipeline.NoopStage{}}
	// Conditionally register IBEXMetadataStage (3.5.D.3). When the flag is off the
	// stage is absent entirely so Process is never invoked; when on, the stage
	// still no-ops per-request if Assemble was not attempted (dirty untouched).
	if embedMetadata {
		stages = append(stages, responsepipeline.IBEXMetadataStage{})
	}
	// ADR-0099 wholesale half: refuse a tool call the operator did not declare. Installed
	// only in allowlist mode; config rejects that mode without a list, so this cannot be an
	// accidental deny-all. The stage is security-critical, so a refusal aborts the request.
	if toolEgress == "allowlist" {
		stages = append(stages, responsepipeline.NewToolScopeStage(toolAllowlist))
	}
	return responsepipeline.NewPipeline(stages, opts...)
}
