package bootstrap

import (
	"context"
	"database/sql"
	"fmt"
	"net/http"
	"time"

	"github.com/Rick1330/ibex-harness/packages/billing"
	"github.com/Rick1330/ibex-harness/packages/budgetledger"
	ibexch "github.com/Rick1330/ibex-harness/packages/clickhouse"
	"github.com/Rick1330/ibex-harness/packages/contextclient"
	"github.com/Rick1330/ibex-harness/packages/directive"
	"github.com/Rick1330/ibex-harness/packages/healthcheck"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/modelpolicy"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/providercap"
	"github.com/Rick1330/ibex-harness/packages/ratelimit"
	"github.com/Rick1330/ibex-harness/packages/redissub"
	"github.com/Rick1330/ibex-harness/packages/revocation"
	"github.com/Rick1330/ibex-harness/packages/tokenizer"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/asyncpool"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/credentials"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionenqueue"
	proxyhttp "github.com/Rick1330/ibex-harness/services/proxy/internal/http"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/sessionsweeper"
	"github.com/redis/go-redis/v9"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc"

	// Register the lib/pq "postgres" driver used by sql.Open for directives + sessions.
	_ "github.com/lib/pq"
)

const (
	httpReadHeaderTimeout = 5 * time.Second
	httpReadTimeout       = 30 * time.Second
	httpWriteTimeout      = 120 * time.Second
	httpIdleTimeout       = 90 * time.Second
)

type proxyCore struct {
	server            *http.Server
	grpcConns         []*grpc.ClientConn
	contextClient     *contextclient.Client
	redisClient       redis.UniversalClient
	pgDB              *sql.DB
	directiveResolver directive.Resolver
	revSub            *revocation.Subscriber
	revCancel         context.CancelFunc
	dirSub            *directive.Subscriber
	dirCancel         context.CancelFunc
	rlConfigSub       *ratelimit.ConfigSubscriber
	rlConfigCancel    context.CancelFunc
	mpSub             *modelpolicy.Subscriber
	mpCancel          context.CancelFunc
	mpPollCancel      context.CancelFunc
	budgetSub         *redissub.OrgSubscriber
	budgetCancel      context.CancelFunc
	budgetCache       *billing.Cache
	usageFactWriter   *billing.UsageFactWriter
	checkpointPool    *asyncpool.Pool
	sessionSweeper    *sessionsweeper.Sweeper
	traceWriter       *ibexch.Writer
	tokenizerReg      *tokenizer.Registry
}

type setupProxyCoreInput struct {
	cfg    config.Config
	log    *logger.Logger
	reg    *ibexmetrics.ProxyRegistry
	tracer trace.Tracer
	deps   bootstrapDeps
}

func setupProxyCore(in setupProxyCoreInput) (*proxyCore, error) {
	assembled, err := assembleProxyCore(assembleProxyCoreInput(in))
	if err != nil {
		return nil, err
	}
	subs, err := startProxySubscribers(assembled, in)
	if err != nil {
		return nil, err
	}
	startSessionSweeper(assembled.sessionSweeper, in.cfg, in.log)
	return finishProxyCore(proxyCoreParts{
		assembled: assembled,
		revSub:    subs.revSub, revCancel: subs.revCancel,
		dirSub: subs.dirSub, dirCancel: subs.dirCancel,
		rlConfigSub: subs.rlSub, rlConfigCancel: subs.rlCancel,
		mpSub: subs.mpSub, mpCancel: subs.mpCancel, mpPollCancel: subs.mpPollCancel,
		budgetSub: subs.budgetSub, budgetCancel: subs.budgetCancel,
	}), nil
}

type startedSubscribers struct {
	revSub       *revocation.Subscriber
	revCancel    context.CancelFunc
	dirSub       *directive.Subscriber
	dirCancel    context.CancelFunc
	rlSub        *ratelimit.ConfigSubscriber
	rlCancel     context.CancelFunc
	mpSub        *modelpolicy.Subscriber
	mpCancel     context.CancelFunc
	mpPollCancel context.CancelFunc
	budgetSub    *redissub.OrgSubscriber
	budgetCancel context.CancelFunc
}

func startProxySubscribers(assembled assembledProxyCore, in setupProxyCoreInput) (startedSubscribers, error) {
	var out startedSubscribers
	var err error
	out.revSub, out.revCancel, err = startRevocationSubscriber(
		assembled.redisClient, assembled.validator, in.log, in.reg,
	)
	if err != nil {
		return out, fmt.Errorf("revocation subscriber: %w", err)
	}
	out.dirSub, out.dirCancel, err = startDirectiveSubscriber(
		assembled.redisClient, assembled.directiveResolver, in.log, in.reg,
	)
	if err != nil {
		stopRevocationOnFailure(out.revSub, out.revCancel)
		return out, fmt.Errorf("directive subscriber: %w", err)
	}
	out.rlSub, out.rlCancel, err = startRateLimitConfigSubscriber(
		assembled.redisClient, assembled.pgDB, assembled.limiter, in.log,
	)
	if err != nil {
		stopSubscribersOnFailure(out)
		return out, fmt.Errorf("rate-limit config subscriber: %w", err)
	}
	out.mpSub, out.mpCancel, err = startModelPolicySubscriber(
		assembled.redisClient, assembled.modelPolicyCache, in.log, in.reg,
	)
	if err != nil {
		stopSubscribersOnFailure(out)
		return out, fmt.Errorf("model-policy subscriber: %w", err)
	}
	out.mpPollCancel = startModelPolicyEpochPoller(assembled.modelPolicyCache, in.log)
	out.budgetSub, out.budgetCancel, err = startBudgetSubscriber(
		assembled.redisClient, assembled.budgetCache, in.log, in.reg,
	)
	if err != nil {
		stopSubscribersOnFailure(out)
		return out, fmt.Errorf("budget subscriber: %w", err)
	}
	return out, nil
}

func stopSubscribersOnFailure(s startedSubscribers) {
	stopRevocationOnFailure(s.revSub, s.revCancel)
	stopDirectiveOnFailure(s.dirSub, s.dirCancel)
	stopRateLimitOnFailure(s.rlSub, s.rlCancel)
	stopModelPolicyOnFailure(s.mpSub, s.mpCancel, s.mpPollCancel)
	stopBudgetOnFailure(s.budgetSub, s.budgetCancel)
}

func stopDirectiveOnFailure(sub *directive.Subscriber, cancel context.CancelFunc) {
	if cancel != nil {
		cancel()
	}
	if sub != nil {
		sub.Stop()
	}
}

func stopRateLimitOnFailure(sub *ratelimit.ConfigSubscriber, cancel context.CancelFunc) {
	if cancel != nil {
		cancel()
	}
	if sub != nil {
		sub.Stop()
	}
}

func stopModelPolicyOnFailure(sub *modelpolicy.Subscriber, cancel, pollCancel context.CancelFunc) {
	if pollCancel != nil {
		pollCancel()
	}
	if cancel != nil {
		cancel()
	}
	if sub != nil {
		sub.Stop()
	}
}

func stopBudgetOnFailure(sub *redissub.OrgSubscriber, cancel context.CancelFunc) {
	if cancel != nil {
		cancel()
	}
	if sub != nil {
		sub.Stop()
	}
}

func stopRevocationOnFailure(sub *revocation.Subscriber, cancel context.CancelFunc) {
	if cancel != nil {
		cancel()
	}
	if sub != nil {
		sub.Stop()
	}
}

type proxyCoreParts struct {
	assembled      assembledProxyCore
	revSub         *revocation.Subscriber
	revCancel      context.CancelFunc
	dirSub         *directive.Subscriber
	dirCancel      context.CancelFunc
	rlConfigSub    *ratelimit.ConfigSubscriber
	rlConfigCancel context.CancelFunc
	mpSub          *modelpolicy.Subscriber
	mpCancel       context.CancelFunc
	mpPollCancel   context.CancelFunc
	budgetSub      *redissub.OrgSubscriber
	budgetCancel   context.CancelFunc
}

func finishProxyCore(parts proxyCoreParts) *proxyCore {
	return &proxyCore{
		server: parts.assembled.server, grpcConns: parts.assembled.grpcConns,
		contextClient: parts.assembled.contextClient,
		redisClient:   parts.assembled.redisClient, pgDB: parts.assembled.pgDB,
		directiveResolver: parts.assembled.directiveResolver,
		revSub:            parts.revSub, revCancel: parts.revCancel,
		dirSub: parts.dirSub, dirCancel: parts.dirCancel,
		rlConfigSub: parts.rlConfigSub, rlConfigCancel: parts.rlConfigCancel,
		mpSub: parts.mpSub, mpCancel: parts.mpCancel, mpPollCancel: parts.mpPollCancel,
		budgetSub: parts.budgetSub, budgetCancel: parts.budgetCancel,
		budgetCache:     parts.assembled.budgetCache,
		usageFactWriter: parts.assembled.usageFactWriter,
		checkpointPool:  parts.assembled.checkpointPool,
		sessionSweeper:  parts.assembled.sessionSweeper,
		traceWriter:     parts.assembled.traceWriter,
		tokenizerReg:    parts.assembled.tokenizerReg,
	}
}

type assembledProxyCore struct {
	server            *http.Server
	grpcConns         []*grpc.ClientConn
	contextClient     *contextclient.Client
	redisClient       redis.UniversalClient
	pgDB              *sql.DB
	validator         auth.TokenValidator
	limiter           ratelimit.Limiter
	directiveResolver directive.Resolver
	checkpointPool    *asyncpool.Pool
	sessionSweeper    *sessionsweeper.Sweeper
	traceWriter       *ibexch.Writer
	tokenizerReg      *tokenizer.Registry
	modelPolicyCache  *modelpolicy.Cache
	modelRouter       proxyhttp.ProviderResolver
	agentDefaults     modelpolicy.AgentDefaultLoader
	budgetCache       *billing.Cache
	usageFactWriter   *billing.UsageFactWriter
}

type proxyInfra struct {
	redisClient       redis.UniversalClient
	limiter           ratelimit.Limiter
	auth              authClients
	ctxClients        contextClients
	pgDB              *sql.DB
	directiveResolver directive.Resolver
	sessionStack      sessionStack
}

type assembleProxyCoreInput setupProxyCoreInput

func assembleProxyCore(in assembleProxyCoreInput) (assembledProxyCore, error) {
	infra, err := assembleProxyInfra(in.cfg, in.log, in.reg, in.tracer)
	if err != nil {
		return assembledProxyCore{}, err
	}
	return finishAssembledCore(finishAssembledCoreInput{
		cfg:    in.cfg,
		log:    in.log,
		reg:    in.reg,
		tracer: in.tracer,
		infra:  infra,
		deps:   in.deps,
	})
}

func assembleProxyInfra(
	cfg config.Config,
	log *logger.Logger,
	reg *ibexmetrics.ProxyRegistry,
	tracer trace.Tracer,
) (proxyInfra, error) {
	redisClient, limiter, err := setupRateLimiter(cfg, log)
	if err != nil {
		return proxyInfra{}, fmt.Errorf("rate limiter: %w", err)
	}
	authBundle, err := setupAuthClients(cfg, log, reg, redisClient)
	if err != nil {
		return proxyInfra{}, fmt.Errorf("auth clients: %w", err)
	}
	contextBundle, err := setupContextClient(cfg, log, reg)
	if err != nil {
		if authBundle.conn != nil {
			_ = authBundle.conn.Close() //nolint:errcheck // best-effort cleanup; preserve dial error
		}
		return proxyInfra{}, fmt.Errorf("context client: %w", err)
	}
	pgDB, directiveResolver, err := setupDirectiveResolver(directiveResolverSetup{
		Config: cfg, Redis: redisClient, Log: log, Reg: reg, OpenDB: openProxyPostgres,
	})
	if err != nil {
		closeProxyGRPCConns(collectGRPCConns(authBundle.conn, contextBundle.conn))
		return proxyInfra{}, fmt.Errorf("directive resolver: %w", err)
	}
	stack, err := setupSessionStack(sessionStackSetup{
		DB: pgDB, Redis: redisClient, Config: cfg, Log: log, Reg: reg, Tracer: tracer,
	})
	if err != nil {
		closeProxyGRPCConns(collectGRPCConns(authBundle.conn, contextBundle.conn))
		return proxyInfra{}, fmt.Errorf("session stack: %w", err)
	}
	return proxyInfra{
		redisClient: redisClient, limiter: limiter, auth: authBundle, ctxClients: contextBundle,
		pgDB: pgDB, directiveResolver: directiveResolver, sessionStack: stack,
	}, nil
}

type finishAssembledCoreInput struct {
	cfg    config.Config
	log    *logger.Logger
	reg    *ibexmetrics.ProxyRegistry
	tracer trace.Tracer
	infra  proxyInfra
	deps   bootstrapDeps
}

func finishAssembledCore(in finishAssembledCoreInput) (assembledProxyCore, error) {
	parts, err := buildRouterAssembleParts(in)
	if err != nil {
		return assembledProxyCore{}, err
	}
	server, err := newHTTPServer(assembledRouterDeps(parts))
	if err != nil {
		return assembledProxyCore{}, fmt.Errorf("http router: %w", err)
	}
	return assembledProxyCore{
		server: server, grpcConns: collectGRPCConns(in.infra.auth.conn, in.infra.ctxClients.conn),
		contextClient: in.infra.ctxClients.client,
		redisClient:   in.infra.redisClient, pgDB: in.infra.pgDB,
		validator: in.infra.auth.validator, limiter: in.infra.limiter,
		directiveResolver: in.infra.directiveResolver,
		checkpointPool:    in.infra.sessionStack.pool, sessionSweeper: in.infra.sessionStack.sweeper,
		traceWriter: parts.traceWriter, tokenizerReg: parts.tokenizerReg,
		modelPolicyCache: parts.mpCache, modelRouter: parts.modelRouter, agentDefaults: parts.agentDefaults,
		budgetCache: parts.budgetCache, usageFactWriter: parts.usageFactWriter,
	}, nil
}

func buildRouterAssembleParts(in finishAssembledCoreInput) (routerAssembleParts, error) {
	providerReg, err := in.deps.buildProviderRegistry(in.cfg, in.log, in.tracer, in.reg)
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("provider registry: %w", err)
	}
	tokenizerReg, err := buildTokenizerRegistry(in.cfg)
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("tokenizer registry: %w", err)
	}
	idempStore, err := newIdempotencyStore(in.infra.redisClient, in.cfg)
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("idempotency store: %w", err)
	}
	terminationLedger, err := idempotency.NewOptionalPostgresLedger(in.infra.pgDB, in.cfg.IdempotencyLedgerLease)
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("termination idempotency ledger: %w", err)
	}
	budgetLedger, err := budgetledger.NewOptionalPostgresLedger(in.infra.pgDB, in.cfg.BudgetReservationLease)
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("budget reservation ledger: %w", err)
	}
	mpCache, modelRouter, agentDefaults, err := buildModelPolicyRuntime(modelPolicyRuntimeInput{
		PGDB:    in.infra.pgDB,
		Base:    providerReg,
		Log:     in.log,
		Metrics: in.reg,
	})
	if err != nil {
		return routerAssembleParts{}, fmt.Errorf("model policy: %w", err)
	}
	budgetCache, err := newBudgetCache(in.infra.pgDB, in.reg)
	if err != nil {
		return routerAssembleParts{}, wrapBudgetCacheErr(err)
	}
	return routerAssembleParts{
		in: in, providerReg: providerReg, tokenizerReg: tokenizerReg,
		idempStore: idempStore, terminationLedger: terminationLedger, budgetLedger: budgetLedger,
		traceWriter: optionalTraceWriter(in.cfg, in.log, in.reg, ibexch.NewWriter),
		modelRouter: modelRouter, agentDefaults: agentDefaults, mpCache: mpCache,
		budgetCache: budgetCache, usageFactWriter: optionalUsageFactWriter(in.cfg.ClickHouseDSN, in.log, in.reg, nil),
	}, nil
}

type routerAssembleParts struct {
	in                finishAssembledCoreInput
	providerReg       *provider.Registry
	tokenizerReg      *tokenizer.Registry
	idempStore        idempotency.Store
	terminationLedger idempotency.Ledger
	budgetLedger      budgetledger.Ledger
	traceWriter       *ibexch.Writer
	modelRouter       proxyhttp.ProviderResolver
	agentDefaults     modelpolicy.AgentDefaultLoader
	mpCache           *modelpolicy.Cache
	budgetCache       *billing.Cache
	usageFactWriter   *billing.UsageFactWriter
}

func assembledRouterDeps(p routerAssembleParts) proxyhttp.RouterDeps {
	in := p.in
	deps := proxyhttp.RouterDeps{
		Config: in.cfg, Logger: in.log, Metrics: in.reg, Tracer: in.tracer,
		Validator: in.infra.auth.validator, AgentVerifier: in.infra.auth.agentVerifier,
		PolicySnapshotFetcher: in.infra.auth.policyFetcher, PolicySnapshotVerifier: in.infra.auth.policyVerifier,
		Limiter: in.infra.limiter, BudgetCache: p.budgetCache, UsageFactWriter: p.usageFactWriter,
		DirectiveResolver: in.infra.directiveResolver,
		SessionStore:      in.infra.sessionStack.store, SessionCache: in.infra.sessionStack.cache,
		CheckpointPool: in.infra.sessionStack.pool, GetOrCreateTimeout: in.cfg.SessionGetOrCreateTO,
		EvidenceStore:    in.infra.sessionStack.evidence,
		Health:           buildProxyHealth(in.cfg, in.infra.auth.client, in.infra.pgDB, p.tokenizerReg),
		ProviderRegistry: p.providerReg,
		ModelRouter:      p.modelRouter,
		AgentDefaults:    p.agentDefaults,
		ResponsePipeline: buildResponsePipeline(responsePipelineWiring{
			log: in.log, reg: in.reg,
			embedMetadata: in.cfg.ContextEmbedMetadata,
			toolEgress:    in.cfg.ToolEgress, toolAllowlist: in.cfg.ToolAllowlist,
		}),
		IdempotencyStore:  p.idempStore,
		TerminationLedger: p.terminationLedger,
		BudgetLedger:      p.budgetLedger,
		ContextClient:     in.infra.ctxClients.client,
		TurnBuffer:        in.infra.sessionStack.turnBuffer,
		ExtractionEnqueue: extractionenqueue.New(extractionenqueue.Config{
			BaseURL:  in.cfg.WorkerEnqueueBaseURL,
			Token:    in.cfg.WorkerEnqueueAPIToken,
			ClaimKey: in.cfg.WorkerEnqueueClaimKey,
			Timeout:  extractionenqueue.DefaultTimeout,
		}),
		CredentialResolver: newCredentialResolver(in.infra.auth.client, in.cfg.AuthValidateTimeout),
	}
	assignTraceWriter(&deps, p.traceWriter)
	return deps
}

func collectGRPCConns(conns ...*grpc.ClientConn) []*grpc.ClientConn {
	out := make([]*grpc.ClientConn, 0, len(conns))
	for _, c := range conns {
		if c != nil {
			out = append(out, c)
		}
	}
	return out
}

func closeProxyGRPCConns(conns []*grpc.ClientConn) {
	for _, c := range conns {
		_ = c.Close() //nolint:errcheck // best-effort cleanup on setup failure
	}
}

// assignTraceWriter sets TraceWriter only when w is non-nil so a nil *Writer
// is not boxed into a non-nil interface value.
func assignTraceWriter(deps *proxyhttp.RouterDeps, w *ibexch.Writer) {
	if w == nil {
		return
	}
	deps.TraceWriter = w
}

func newCredentialResolver(client authv1.AuthServiceClient, rpcTimeout time.Duration) proxyhttp.CredentialResolver {
	if client == nil {
		return nil
	}
	resolver, err := credentials.NewCachedResolverWithTimeout(
		client, credentials.DefaultCacheTTL, rpcTimeout,
	)
	if err != nil {
		return nil
	}
	return resolver
}

func buildProxyHealth(cfg config.Config, authClient authv1.AuthServiceClient, pgDB *sql.DB, tokenizerReg *tokenizer.Registry) *healthcheck.Server {
	critical := map[string]healthcheck.Checker{
		"auth_grpc": healthcheck.AuthGRPC(authClient, cfg.AuthValidateTimeout),
		"redis":     healthcheck.RedisPing(cfg.RedisURL),
	}
	// Postgres is a hard dependency for directive, session, and idempotency
	// storage: a failed SELECT 1 must fail readiness (503) rather than degrade.
	if pgDB != nil {
		critical["postgres"] = healthcheck.PostgresSelect1(pgDB)
	}
	healthSrv := &healthcheck.Server{CriticalCheckers: critical}
	advisory := map[string]healthcheck.Checker{}
	if cfg.SelfHosted.Enabled {
		advisory["selfhosted_llm"] = newSelfHostedReadyChecker(
			cfg.SelfHosted.NormalizeBaseURL(),
			cfg.SelfHosted.APIKey,
		)
	}
	if tokenizerReg != nil {
		advisory["tokenizer"] = newTokenizerReadyChecker(tokenizerReg)
	}
	if len(advisory) > 0 {
		healthSrv.AdvisoryCheckers = advisory
	}
	return healthSrv
}

func newHTTPServer(deps proxyhttp.RouterDeps) (*http.Server, error) {
	if deps.CapabilityManifest == nil {
		manifest, err := providercap.LoadDefaultAllowStale(time.Now().UTC())
		if err != nil {
			return nil, fmt.Errorf("provider capability manifest: %w", err)
		}
		deps.CapabilityManifest = manifest
	}
	handler, err := proxyhttp.NewRouter(deps)
	if err != nil {
		return nil, err
	}
	return &http.Server{
		Addr:              ":" + deps.Config.Port,
		Handler:           handler,
		ReadHeaderTimeout: httpReadHeaderTimeout,
		ReadTimeout:       httpReadTimeout,
		WriteTimeout:      httpWriteTimeout,
		IdleTimeout:       httpIdleTimeout,
	}, nil
}
