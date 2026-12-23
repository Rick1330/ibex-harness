package main

import (
	"context"
	"crypto/tls"
	"database/sql"
	"fmt"
	"net"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/Rick1330/ibex-harness/packages/healthcheck"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/policysnapshot"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/packages/ratelimit"
	"github.com/Rick1330/ibex-harness/packages/revocation"
	"github.com/Rick1330/ibex-harness/packages/telemetry"
	"github.com/Rick1330/ibex-harness/services/auth/internal/config"
	grpcserver "github.com/Rick1330/ibex-harness/services/auth/internal/grpc"
	authhttp "github.com/Rick1330/ibex-harness/services/auth/internal/http"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
	"github.com/Rick1330/ibex-harness/services/auth/internal/service"
	"github.com/Rick1330/ibex-harness/services/auth/internal/sessionjwt"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	_ "github.com/lib/pq"
	"github.com/redis/go-redis/v9"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
)

func main() {
	os.Exit(run(os.Args[1:]))
}

func run(args []string) int {
	return runBootstrap(args, nil)
}

type bootstrapResources struct {
	db          *sql.DB
	providers   *telemetry.Providers
	redisClient redis.UniversalClient
	grpcSrv     *grpc.Server
	grpcLis     net.Listener
}

func (r *bootstrapResources) cleanup() {
	if r.grpcLis != nil {
		_ = r.grpcLis.Close()
	}
	if r.grpcSrv != nil {
		r.grpcSrv.Stop()
	}
	if r.redisClient != nil {
		_ = r.redisClient.Close()
	}
	if r.providers != nil {
		_ = r.providers.Shutdown(context.Background())
	}
	if r.db != nil {
		_ = r.db.Close()
	}
}

func runBootstrap(_ []string, signalCh chan os.Signal) int {
	cfg, log, ok := loadAuthBootstrap()
	if !ok {
		return 1
	}

	res := &bootstrapResources{}
	handoff := false
	defer func() {
		if !handoff {
			res.cleanup()
		}
	}()

	runtime, err := initAuthRuntime(cfg, log, res)
	if err != nil {
		return 1
	}

	httpServer := newAuthHTTPServer(authHTTPServerOpts{
		Config: cfg, Log: log, Reg: runtime.reg, Tracer: runtime.tracer, DB: res.db,
	})

	handoff = true
	return runWithShutdown(shutdownOpts{
		cfg: cfg, logger: log, providers: res.providers, grpcSrv: res.grpcSrv, grpcLis: res.grpcLis,
		httpServer: httpServer, db: res.db, redisClient: runtime.deps.redisClient,
		tokenSvc: runtime.deps.tokenSvc, signalCh: signalCh,
	})
}

type authRuntime struct {
	reg    *ibexmetrics.AuthRegistry
	deps   authServiceDeps
	tracer trace.Tracer
}

func initAuthRuntime(cfg config.Config, log *logger.Logger, res *bootstrapResources) (authRuntime, error) {
	db, err := openVerifiedAuthPostgres(cfg)
	if err != nil {
		log.ErrorCtx(context.Background(), "postgres open or login verification failed", "error", err)
		return authRuntime{}, err
	}
	res.db = db

	reg := ibexmetrics.NewAuth(ibexmetrics.AuthConfig{ServiceName: cfg.ServiceName, DB: db})
	deps, err := initAuthServices(cfg, db, log, reg)
	if err != nil {
		log.ErrorCtx(context.Background(), "auth services init failed", "error", err)
		return authRuntime{}, err
	}
	res.redisClient = deps.redisClient

	providers, tracer, err := initAuthTelemetry(cfg, log)
	if err != nil {
		return authRuntime{}, err
	}
	res.providers = providers

	grpcSrv, grpcLis, err := startAuthGRPC(cfg, deps, reg)
	if err != nil {
		log.ErrorCtx(context.Background(), "grpc startup failed", "error", err)
		return authRuntime{}, err
	}
	res.grpcSrv, res.grpcLis = grpcSrv, grpcLis

	return authRuntime{reg: reg, deps: deps, tracer: tracer}, nil
}

func loadAuthBootstrap() (config.Config, *logger.Logger, bool) {
	cfg, err := config.Load()
	if err != nil {
		logger.BootstrapError("invalid configuration", err)
		return config.Config{}, nil, false
	}
	log, err := logger.New(logger.Config{Service: cfg.ServiceName, Level: cfg.LogLevel})
	if err != nil {
		logger.BootstrapError("logger init failed", err)
		return config.Config{}, nil, false
	}
	return cfg, log, true
}

type authServiceDeps struct {
	validator            *token.Validator
	serviceCredValidator *token.ServiceCredentialValidator
	tokenSvc             *service.TokenService
	credSvc              *service.ProviderCredentialService
	totpSvc              *service.TotpService
	sessionIssuer        *sessionjwt.Issuer
	policyIssuer         *policysnapshot.Issuer
	agentsRepo           *repository.AgentsRepository
	redisClient          redis.UniversalClient
	validateLimiter      ratelimit.KeyedLimiter
	log                  *logger.Logger
}

func initAuthServices(
	cfg config.Config,
	db *sql.DB,
	log *logger.Logger,
	reg *ibexmetrics.AuthRegistry,
) (authServiceDeps, error) {
	core, err := initAuthTokenCore(cfg, db, log, reg)
	if err != nil {
		return authServiceDeps{}, err
	}
	credSvc, err := newProviderCredentialService(cfg, db, reg)
	if err != nil {
		return authServiceDeps{}, err
	}
	sessionIssuer, totpSvc, err := newSessionAndTotp(cfg, db, core.redisClient)
	if err != nil {
		return authServiceDeps{}, err
	}
	policyIssuer, err := newPolicySnapshotIssuer(cfg)
	if err != nil {
		return authServiceDeps{}, err
	}
	return authServiceDeps{
		validator: core.validator, serviceCredValidator: core.serviceCredValidator, tokenSvc: core.tokenSvc, credSvc: credSvc,
		totpSvc: totpSvc, sessionIssuer: sessionIssuer, policyIssuer: policyIssuer,
		agentsRepo: core.agentsRepo, redisClient: core.redisClient,
		validateLimiter: core.validateLimiter, log: log,
	}, nil
}

// newPolicySnapshotIssuer returns nil when no signing key is configured
// (development only); IssuePolicySnapshot then fails closed with
// FailedPrecondition.
func newPolicySnapshotIssuer(cfg config.Config) (*policysnapshot.Issuer, error) {
	if strings.TrimSpace(cfg.PolicySigningKeyPEM) == "" {
		return nil, nil
	}
	issuer, err := policysnapshot.NewIssuer(cfg.PolicyIssuerConfig())
	if err != nil {
		return nil, fmt.Errorf("policy snapshot issuer: %w", err)
	}
	return issuer, nil
}

func newSessionAndTotp(
	cfg config.Config,
	db *sql.DB,
	redisClient redis.UniversalClient,
) (*sessionjwt.Issuer, *service.TotpService, error) {
	sessionIssuer, err := newSessionIssuer(cfg)
	if err != nil {
		return nil, nil, err
	}
	if err := attachRedisJTIStore(sessionIssuer, redisClient); err != nil {
		return nil, nil, err
	}
	return finishSessionTotp(cfg, db, redisClient, sessionIssuer)
}

func finishSessionTotp(
	cfg config.Config,
	db *sql.DB,
	redisClient redis.UniversalClient,
	sessionIssuer *sessionjwt.Issuer,
) (*sessionjwt.Issuer, *service.TotpService, error) {
	totpSvc, err := newTotpService(cfg, db, sessionIssuer)
	if err != nil {
		return nil, nil, err
	}
	if err := attachRedisTOTPAttempts(cfg, totpSvc, redisClient); err != nil {
		return nil, nil, err
	}
	return sessionIssuer, totpSvc, nil
}

func attachRedisJTIStore(sessionIssuer *sessionjwt.Issuer, redisClient redis.UniversalClient) error {
	if sessionIssuer == nil {
		return nil
	}
	// Session issuance requires a shared JTI store so refresh replay is consistent
	// across replicas. Do not retain process-local MemoryJTIStore when JWT signing is on.
	// Single-instance exception: omit JWT_PRIVATE_KEY_PEM (no session issuer).
	if redisClient == nil {
		return fmt.Errorf("REDIS_URL is required when JWT_PRIVATE_KEY_PEM enables session issuance")
	}
	jtiStore, err := sessionjwt.NewRedisJTIStore(redisClient)
	if err != nil {
		return err
	}
	sessionIssuer.WithJTIStore(jtiStore)
	return nil
}

func attachRedisTOTPAttempts(cfg config.Config, totpSvc *service.TotpService, redisClient redis.UniversalClient) error {
	if totpSvc == nil || !cfg.TOTPEnabled {
		// Single-instance / Redis-less: leave the default in-process gate; TOTP RPCs stay disabled.
		return nil
	}
	// Multi-replica lockouts require Redis when TOTP is enabled.
	if redisClient == nil {
		return fmt.Errorf("REDIS_URL is required when IBEX_AUTH_TOTP_ENABLED=true (shared attempt gate)")
	}
	gate, err := service.NewRedisTOTPAttempts(redisClient, 0, 0)
	if err != nil {
		return err
	}
	totpSvc.WithAttemptGate(gate)
	return nil
}

func newSessionIssuer(cfg config.Config) (*sessionjwt.Issuer, error) {
	pem := strings.TrimSpace(cfg.JWTPrivateKeyPEM)
	if pem == "" {
		return nil, nil
	}
	return sessionjwt.NewIssuer(sessionjwt.IssuerConfig{
		PrivateKeyPEM: sessionjwt.PrivateKeyPEM(pem),
		Issuer:        sessionjwt.TokenIssuer(cfg.JWTIssuer),
		Audience:      sessionjwt.TokenAudience(cfg.JWTAudience),
		AccessTTL:     cfg.JWTAccessTTL,
		RefreshTTL:    cfg.JWTRefreshTTL,
		StepUpTTL:     cfg.JWTStepUpTTL,
	})
}

func newTotpService(cfg config.Config, db *sql.DB, jwt *sessionjwt.Issuer) (*service.TotpService, error) {
	return service.NewTotpService(
		repository.NewTotpSecretRepo(db),
		service.MasterKeyConfig{Encoded: cfg.CredentialsMasterKey, KeyID: cfg.CredentialsMasterKeyID},
		cfg.TOTPEnabled,
		jwt,
	)
}

type authTokenCore struct {
	validator            *token.Validator
	serviceCredValidator *token.ServiceCredentialValidator
	tokenSvc             *service.TokenService
	agentsRepo           *repository.AgentsRepository
	redisClient          redis.UniversalClient
	validateLimiter      ratelimit.KeyedLimiter
}

func initAuthTokenCore(
	cfg config.Config,
	db *sql.DB,
	log *logger.Logger,
	reg *ibexmetrics.AuthRegistry,
) (authTokenCore, error) {
	repo, err := repository.NewTokensRepository(db, reg)
	if err != nil {
		return authTokenCore{}, err
	}
	agentsRepo := repository.NewAgentsRepository(db, reg)
	usersRepo := repository.NewUsersRepository(db, reg)
	lookup, err := token.NewRepoLookup(repo)
	if err != nil {
		return authTokenCore{}, err
	}
	validator, err := token.NewValidator(lookup, cfg.Argon2)
	if err != nil {
		return authTokenCore{}, fmt.Errorf("token validator: %w", err)
	}
	serviceCredValidator, err := newServiceCredentialValidator(db, reg)
	if err != nil {
		return authTokenCore{}, err
	}
	redisClient, publisher, err := setupRevocationPublisher(cfg, log, reg)
	if err != nil {
		return authTokenCore{}, err
	}
	validateLimiter, err := newValidateTokenLimiter(cfg, redisClient, log)
	if err != nil {
		return authTokenCore{}, fmt.Errorf("validate token rate limiter: %w", err)
	}
	subjects, err := service.NewRepoTokenSubjects(agentsRepo, service.UsersFinder(usersRepo))
	if err != nil {
		return authTokenCore{}, err
	}
	tokenSvc := service.NewTokenService(repo, cfg.Argon2, log, publisher).WithSubjectLookup(subjects)
	return authTokenCore{
		validator: validator, serviceCredValidator: serviceCredValidator, tokenSvc: tokenSvc, agentsRepo: agentsRepo,
		redisClient: redisClient, validateLimiter: validateLimiter,
	}, nil
}

// newServiceCredentialValidator wires the per-org, purpose-bound service
// credential lookup (ADR-0103).
func newServiceCredentialValidator(
	db *sql.DB,
	reg *ibexmetrics.AuthRegistry,
) (*token.ServiceCredentialValidator, error) {
	credRepo, err := repository.NewServiceCredentialsRepository(db, reg)
	if err != nil {
		return nil, fmt.Errorf("service credentials repository: %w", err)
	}
	validator, err := token.NewServiceCredentialValidator(credRepo)
	if err != nil {
		return nil, fmt.Errorf("service credential validator: %w", err)
	}
	return validator, nil
}

func newProviderCredentialService(
	cfg config.Config,
	db *sql.DB,
	reg *ibexmetrics.AuthRegistry,
) (*service.ProviderCredentialService, error) {
	credRepo, err := repository.NewProviderCredentialsRepository(db, reg)
	if err != nil {
		return nil, err
	}
	return service.NewProviderCredentialService(
		credRepo,
		service.MasterKeyConfig{
			Encoded: cfg.CredentialsMasterKey,
			KeyID:   cfg.CredentialsMasterKeyID,
		},
	)
}

const (
	validateTokenRateKeyPrefix = "ratelimit:auth:validate"
)

// newRedisKeyed constructs the Redis keyed limiter (overridable in unit tests).
var newRedisKeyed = ratelimit.NewRedisKeyed

func newValidateTokenLimiter(
	cfg config.Config,
	redisClient redis.UniversalClient,
	log *logger.Logger,
) (ratelimit.KeyedLimiter, error) {
	if redisClient == nil {
		log.WarnCtx(context.Background(),
			"ValidateToken rate limit disabled; REDIS_URL empty (private-network assumption)")
		return ratelimit.NoopKeyed(), nil
	}
	limiter, err := newRedisKeyed(redisClient, ratelimit.RedisKeyedConfig{
		DefaultRPM: cfg.ValidateTokenRPM,
		KeyPrefix:  validateTokenRateKeyPrefix,
	})
	if err != nil {
		return nil, fmt.Errorf("ValidateToken rate limiter: %w", err)
	}
	log.InfoCtx(context.Background(), "ValidateToken rate limit configured",
		"rpm", cfg.ValidateTokenRPM, "key_prefix", validateTokenRateKeyPrefix)
	return limiter, nil
}

func newAuthGRPCServer(cfg config.Config, deps authServiceDeps, reg *ibexmetrics.AuthRegistry) (*grpc.Server, error) {
	transport, err := authGRPCServerTransportCredentials(cfg)
	if err != nil {
		return nil, err
	}
	opts := []grpc.ServerOption{
		grpc.ChainUnaryInterceptor(
			grpcserver.MetricsUnaryInterceptor(reg),
			grpcserver.ValidateTokenRateLimitInterceptor(grpcserver.ValidateRateLimitOpts{
				Limiter: deps.validateLimiter,
				Log:     deps.log,
			}),
			grpcserver.AuthzUnaryInterceptorWithServiceCredentials(deps.validator, deps.serviceCredValidator),
		),
	}
	if transport != nil {
		opts = append(opts, grpc.Creds(transport))
	}
	grpcSrv := grpc.NewServer(opts...)
	if err := registerAuthGRPC(grpcSrv, deps, reg); err != nil {
		return nil, fmt.Errorf("register auth grpc: %w", err)
	}
	return grpcSrv, nil
}

// authGRPCServerTransportCredentials returns nil for a plaintext development
// server and TLS credentials otherwise. The environment check duplicates
// Config.Validate deliberately: a Config assembled by hand must not silently
// serve plaintext outside development (ADR-0097 §4, fail closed).
func authGRPCServerTransportCredentials(cfg config.Config) (credentials.TransportCredentials, error) {
	pair, err := cfg.LoadGRPCTLSCertificate()
	if err != nil {
		return nil, err
	}
	if pair == nil {
		if cfg.Environment != "development" {
			return nil, fmt.Errorf("IBEX_AUTH_GRPC_TLS_CERT_FILE and IBEX_AUTH_GRPC_TLS_KEY_FILE are required when IBEX_ENV is not development")
		}
		return nil, nil
	}
	return credentials.NewTLS(&tls.Config{
		Certificates: []tls.Certificate{*pair},
		MinVersion:   tls.VersionTLS12,
	}), nil
}

func setupRevocationPublisher(
	cfg config.Config,
	log *logger.Logger,
	reg *ibexmetrics.AuthRegistry,
) (redis.UniversalClient, revocation.Publisher, error) {
	if cfg.RedisURL == "" {
		log.InfoCtx(context.Background(), "revocation publisher disabled; REDIS_URL empty")
		return nil, revocation.NoopPublisher{}, nil
	}
	client, err := ratelimit.ParseRedisURL(cfg.RedisURL)
	if err != nil {
		return nil, nil, fmt.Errorf("redis client init: %w", err)
	}
	pub, err := revocation.NewRedisPublisher(client, log, reg)
	if err != nil {
		_ = client.Close()
		return nil, nil, err
	}
	log.InfoCtx(context.Background(), "revocation publisher configured", "channel", revocation.Channel)
	return client, pub, nil
}

func configurePostgresPool(db *sql.DB) {
	db.SetMaxOpenConns(10)
	db.SetMaxIdleConns(5)
	db.SetConnMaxLifetime(30 * time.Minute)
}

func startAuthGRPC(
	cfg config.Config,
	deps authServiceDeps,
	reg *ibexmetrics.AuthRegistry,
) (*grpc.Server, net.Listener, error) {
	grpcSrv, err := newAuthGRPCServer(cfg, deps, reg)
	if err != nil {
		return nil, nil, fmt.Errorf("auth grpc server: %w", err)
	}
	addr := config.ListenAddress(cfg.GRPCPort)
	lis, err := net.Listen("tcp", addr)
	if err != nil {
		return nil, nil, fmt.Errorf("listen auth grpc addr=%s: %w", addr, err)
	}
	return grpcSrv, lis, nil
}

func initAuthTelemetry(cfg config.Config, log *logger.Logger) (*telemetry.Providers, trace.Tracer, error) {
	providers, tracer, err := telemetry.InitTracer(context.Background(), cfg.Telemetry, "ibex-auth")
	if err != nil {
		log.ErrorCtx(context.Background(), "telemetry init failed", "error", err)
		return nil, nil, err
	}
	return providers, tracer, nil
}

func openAuthPostgres(cfg config.Config) (*sql.DB, error) {
	db, err := sql.Open("postgres", cfg.PostgresDSN)
	if err != nil {
		return nil, err
	}
	configurePostgresPool(db)
	return db, nil
}

type authHTTPServerOpts struct {
	Config config.Config
	Log    *logger.Logger
	Reg    *ibexmetrics.AuthRegistry
	Tracer trace.Tracer
	DB     *sql.DB
}

func newAuthHTTPServer(opts authHTTPServerOpts) *http.Server {
	healthSrv := &healthcheck.Server{
		CriticalCheckers: map[string]healthcheck.Checker{
			"postgres": healthcheck.PostgresSelect1(opts.DB),
			"grpc":     healthcheck.TCPReachable(config.ListenAddress(opts.Config.GRPCPort)),
		},
	}
	return &http.Server{
		Addr:              config.ListenAddress(opts.Config.Port),
		Handler:           authhttp.NewRouter(opts.Log, opts.Reg, opts.Tracer, healthSrv),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      120 * time.Second,
		IdleTimeout:       90 * time.Second,
	}
}

func registerAuthGRPC(grpcSrv *grpc.Server, deps authServiceDeps, reg *ibexmetrics.AuthRegistry) error {
	agentSvc, err := service.NewAgentService(deps.agentsRepo)
	if err != nil {
		return fmt.Errorf("agent service: %w", err)
	}
	srv, err := grpcserver.NewServer(grpcserver.ServerDeps{
		Validator:            deps.validator,
		TokenService:         deps.tokenSvc,
		AgentService:         agentSvc,
		CredService:          deps.credSvc,
		TotpService:          optionalTotp(deps.totpSvc),
		SessionIssuer:        optionalSessionIssuer(deps.sessionIssuer),
		PolicySnapshotIssuer: optionalPolicyIssuer(deps.policyIssuer),
		Metrics:              reg,
		Log:                  deps.log,
	})
	if err != nil {
		return fmt.Errorf("grpc auth service: %w", err)
	}
	authv1.RegisterAuthServiceServer(grpcSrv, srv)
	return nil
}

func optionalTotp(svc *service.TotpService) interface {
	BeginEnrollment(ctx context.Context, p service.BeginEnrollmentParams) (string, error)
	ConfirmEnrollment(ctx context.Context, p service.ConfirmEnrollmentParams) error
	CreateStepUp(ctx context.Context, p service.CreateStepUpParams) (string, time.Time, error)
} {
	if svc == nil {
		return nil
	}
	return svc
}

func optionalSessionIssuer(iss *sessionjwt.Issuer) interface {
	IssuePair(p sessionjwt.IssuePairParams) (access, refresh string, accessExp, refreshExp time.Time, err error)
	RefreshPair(ctx context.Context, refreshToken sessionjwt.RefreshToken) (access, refresh string, accessExp, refreshExp time.Time, err error)
} {
	if iss == nil {
		return nil
	}
	return iss
}

func optionalPolicyIssuer(iss *policysnapshot.Issuer) interface {
	Issue(p policysnapshot.IssueParams) (policysnapshot.Envelope, error)
} {
	if iss == nil {
		return nil
	}
	return iss
}
