package session

import (
	"context"
	"time"

	"github.com/Rick1330/ibex-harness/packages/billing"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionbuffer"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

// CaptureTraceArgs groups identity + turn data for CaptureTraceSnapshot.
type CaptureTraceArgs struct {
	Meta    SnapshotMeta
	In      CheckpointInput
	Outcome httptrace.RequestOutcome
}

// CaptureTraceSnapshot builds an AssembleInput from injected meta + turn data.
func CaptureTraceSnapshot(args CaptureTraceArgs) (httptrace.AssembleInput, bool) {
	if !snapshotMetaValid(args.Meta) {
		return httptrace.AssembleInput{}, false
	}
	completed := time.Now().UTC()
	return httptrace.AssembleInput{
		RequestID:          args.Meta.RequestID,
		TraceID:            args.Meta.TraceID,
		RootSpanID:         args.Meta.RootSpanID,
		OrgID:              args.Meta.OrgID,
		AgentID:            args.Meta.AgentID,
		SessionID:          args.Meta.SessionID,
		Model:              args.In.Model,
		Provider:           args.In.Provider,
		Streaming:          resolveStreaming(args.In, args.Outcome),
		Usage:              args.In.Usage,
		DirectiveVersionID: args.Meta.DirectiveVersionID,
		ContextAssemblyMs:  args.Meta.ContextAssemblyMs,
		ScoreSchema:        args.Meta.ScoreSchema,
		Completeness:       completenessFromOutcome(args.Outcome),
		Timings: httptrace.RequestTimings{
			AuthMs:       args.Meta.AuthMs,
			DirectiveMs:  args.Meta.DirectiveMs,
			ProviderTTFB: args.In.Latency,
			RequestedAt:  requestedAtOr(args.Meta, completed),
			CompletedAt:  completed,
		},
		Outcome: httptrace.RequestOutcome{
			StatusCode: defaultCompleteStatus(args.Outcome),
			IsComplete: args.Outcome.IsComplete,
			ErrorCode:  args.Outcome.ErrorCode,
		},
		OriginalModel:  args.In.OriginalModel,
		FallbackModel:  args.In.FallbackModel,
		FallbackReason: args.In.FallbackReason,
	}, true
}

func snapshotMetaValid(meta SnapshotMeta) bool {
	if meta.RequestID == "" {
		return false
	}
	if meta.OrgID == uuid.Nil {
		return false
	}
	return meta.AgentID != uuid.Nil
}

func requestedAtOr(meta SnapshotMeta, completed time.Time) time.Time {
	if meta.RequestedAt.IsZero() {
		return completed
	}
	return meta.RequestedAt.UTC()
}

func defaultCompleteStatus(outcome httptrace.RequestOutcome) uint16 {
	if outcome.StatusCode != 0 {
		return outcome.StatusCode
	}
	if outcome.IsComplete {
		return 200
	}
	return 0
}

func resolveStreaming(in CheckpointInput, outcome httptrace.RequestOutcome) bool {
	if outcome.StreamRequested {
		return true
	}
	return in.IsStreaming
}

func completenessFromOutcome(outcome httptrace.RequestOutcome) string {
	if outcomeCompleteOK(outcome) {
		return "complete"
	}
	return "partial"
}

func outcomeCompleteOK(outcome httptrace.RequestOutcome) bool {
	if !outcome.IsComplete || outcome.ErrorCode != "" {
		return false
	}
	return outcome.StatusCode == 0 || outcome.StatusCode < 400
}

// EmitTrace writes an assembled row; failures are logged and never surface to clients.
func EmitTrace(w httptrace.TraceWriter, log *logger.Logger, snap httptrace.AssembleInput) {
	if w == nil {
		return
	}
	err := w.Write(httptrace.Assemble(snap))
	if err == nil || log == nil {
		return
	}
	ctx := context.Background()
	if snap.RequestID != "" {
		ctx = reqid.WithRequestID(ctx, snap.RequestID)
	}
	log.WarnCtx(ctx, "trace emit failed",
		"error", err,
		"request_id", snap.RequestID,
		"org_id", snap.OrgID.String(),
	)
}

// EnqueuePostResponse runs optional checkpoint + turn buffer + trace emit.
// Buffer append runs synchronously so terminate cannot race an empty drain;
// checkpoint and trace remain on the bounded pool.
func EnqueuePostResponse(job PostResponseJob) {
	flushBuffer(job)
	runDeferredPostResponse(job)
}

func flushBuffer(job PostResponseJob) {
	if !job.DoBuffer {
		return
	}
	job.Deps.appendExtractionTurns(job.BufferKey, job.BufferTurns)
}

func runDeferredPostResponse(job PostResponseJob) {
	if !deferredPostResponseNeeded(job) {
		return
	}
	run := func() { executeDeferredPostResponse(job) }
	if job.Deps.Pool == nil {
		run()
		return
	}
	if evidenceOrUsageFactOnlyJob(job) {
		submitEvidenceFailOpen(job, run)
		return
	}
	job.Deps.Pool.Submit(run)
}

func evidenceOrUsageFactOnlyJob(job PostResponseJob) bool {
	if job.DoCheckpoint || job.DoTrace {
		return false
	}
	return job.DoEvidence || job.DoUsageFact
}

func submitEvidenceFailOpen(job PostResponseJob, run func()) {
	if job.Deps.Pool.TrySubmit(run) {
		return
	}
	logEvidencePoolDrop(job)
}

func logEvidencePoolDrop(job PostResponseJob) {
	if job.Log == nil {
		return
	}
	ctx := context.Background()
	if job.Snap.RequestID != "" {
		ctx = reqid.WithRequestID(ctx, job.Snap.RequestID)
	}
	job.Log.WarnCtx(ctx, "evidence persist dropped: pool full",
		"request_id", job.Snap.RequestID,
		"org_id", job.Snap.OrgID.String(),
	)
}

func deferredPostResponseNeeded(job PostResponseJob) bool {
	return job.DoCheckpoint || job.DoTrace || job.DoEvidence || job.DoUsageFact
}

func executeDeferredPostResponse(job PostResponseJob) {
	if job.DoCheckpoint {
		ckID := job.Deps.RunCheckpoint(job.Params, job.ExternalID)
		if ckID != uuid.Nil {
			job.Snap.CheckpointID = &ckID
		}
	}
	if job.DoTrace {
		EmitTrace(job.TraceWriter, job.Log, job.Snap)
	}
	if job.DoUsageFact {
		EmitUsageFact(job.UsageFactWriter, job.Log, job.UsageFact)
	}
	if job.DoEvidence {
		persistDeferredEvidence(job)
	}
}

// EmitUsageFact writes a usage fact; write errors (including buffer-full rejects) are logged.
func EmitUsageFact(w UsageFactWriter, log *logger.Logger, fact billing.UsageFact) {
	if w == nil {
		return
	}
	if err := w.Write(fact); err != nil && log != nil {
		log.WarnCtx(context.Background(), "usage fact write failed",
			"request_id", fact.RequestID,
			"error", err,
		)
	}
}

func persistDeferredEvidence(job PostResponseJob) {
	meta := SnapshotMeta{
		RequestID:          job.Snap.RequestID,
		TraceID:            job.Snap.TraceID,
		RootSpanID:         job.Snap.RootSpanID,
		DirectiveVersionID: job.Snap.DirectiveVersionID,
		ContextAssemblyMs:  job.Snap.ContextAssemblyMs,
		ScoreSchema:        job.Snap.ScoreSchema,
		EvidenceExtras:     job.EvidenceExtras,
	}
	ctx, cancel := context.WithTimeout(context.Background(), CheckpointTaskTimeout)
	defer cancel()
	if job.Snap.RequestID != "" {
		ctx = reqid.WithRequestID(ctx, job.Snap.RequestID)
	}
	fenceStore, ok := job.Deps.Store.(evidenceFenceLookup)
	if !ok {
		logDeferredEvidenceWithheld(job, ctx)
		return
	}
	in, err := BuildCertifiedEvidenceRun(ctx, fenceStore, job.Snap, meta, job.EvidenceExtras)
	if err != nil {
		logDeferredEvidenceWithheld(job, ctx)
		return
	}
	persistDeferredEvidenceRun(job, ctx, in)
}

func persistDeferredEvidenceRun(job PostResponseJob, ctx context.Context, in evidenceoutbox.RunInput) {
	outcome := PersistEvidenceForProfile(ctx, job.Deps.Evidence, in, EvidenceAckProfile{Required: true})
	if outcome.Err != nil && job.Log != nil {
		job.Log.WarnCtx(ctx, "evidence persist failed",
			"outcome", string(outcome.Status),
			"request_id", in.RequestID,
			"org_id", in.OrgID.String(),
		)
	}
}

func logDeferredEvidenceWithheld(job PostResponseJob, ctx context.Context) {
	if job.Log == nil {
		return
	}
	job.Log.WarnCtx(ctx, "evidence run withheld",
		"outcome", string(EvidenceAckUnavailable),
		"request_id", job.Snap.RequestID,
		"org_id", job.Snap.OrgID.String(),
	)
}

// PreparePostResponseInput groups deps and turn data for PreparePostResponse.
type PreparePostResponseInput struct {
	Deps            LifecycleDeps
	Writer          httptrace.TraceWriter
	UsageFactWriter UsageFactWriter
	UsageFact       *billing.UsageFact
	Log             *logger.Logger
	Resolved        Resolved
	Meta            SnapshotMeta
	In              CheckpointInput
	Outcome         httptrace.RequestOutcome
}

// PreparePostResponse decides checkpoint/trace/buffer work and builds a submit job.
func PreparePostResponse(in PreparePostResponseInput) PostResponseJob {
	snap, snapOK := CaptureTraceSnapshot(CaptureTraceArgs{
		Meta: in.Meta, In: in.In, Outcome: in.Outcome,
	})
	doCheckpoint := WantCheckpoint(in.Deps, in.Resolved, in.In, in.Outcome)
	doTrace := snapOK && httptrace.EffectiveWriter(in.Writer) != nil
	doEvidence := snapOK && EffectiveEvidence(in.Deps.Evidence) != nil && firstNonEmpty(snap.TraceID, in.Meta.TraceID) != ""
	doBuffer := wantExtractionBuffer(in)
	doUsageFact := in.UsageFact != nil && in.UsageFactWriter != nil
	job := PostResponseJob{
		Deps: in.Deps, In: in.In, Meta: in.Meta, Snap: snap, SnapOK: snapOK,
		DoCheckpoint: doCheckpoint, DoTrace: doTrace, DoEvidence: doEvidence, DoBuffer: doBuffer,
		DoUsageFact: doUsageFact,
		TraceWriter: in.Writer, UsageFactWriter: in.UsageFactWriter, Log: in.Log,
		EvidenceExtras: in.Meta.EvidenceExtras,
	}
	if doUsageFact {
		job.UsageFact = *in.UsageFact
	}
	if doCheckpoint {
		job.Params = BuildCheckpointParams(in.Resolved, in.In, in.Meta.RequestID)
		job.ExternalID = in.Resolved.ExternalID
	}
	if doBuffer {
		job.BufferKey = extractionbuffer.LookupKey{
			OrgID: in.Meta.OrgID, AgentID: in.Meta.AgentID, ExternalID: in.Resolved.ExternalID,
		}
		job.BufferTurns = extractionTurnsFromInput(in.Resolved.TurnIndex, in.In)
	}
	return job
}

// wantExtractionBuffer is true for successful/streaming turns when tenant + sticky
// ids are present — including sticky-only sessions that skip durable checkpoints.
func wantExtractionBuffer(in PreparePostResponseInput) bool {
	if in.Deps.TurnBuffer == nil {
		return false
	}
	if in.Meta.OrgID == uuid.Nil || in.Meta.AgentID == uuid.Nil {
		return false
	}
	if in.Resolved.ExternalID == "" {
		return false
	}
	return in.Outcome.IsComplete || in.In.IsStreaming
}

func extractionTurnsFromInput(turnIndex int, in CheckpointInput) []extractionbuffer.Turn {
	lastUser := ""
	for i := len(in.Messages) - 1; i >= 0; i-- {
		if in.Messages[i].Role == "user" && in.Messages[i].Content != "" {
			lastUser = in.Messages[i].Content
			break
		}
	}
	return extractionbuffer.TurnsFromChat(turnIndex, lastUser, in.CompletionText)
}
