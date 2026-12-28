//go:build integration

package integrationtest

import (
	"context"
	"database/sql"
	"net"
	"net/url"
	"os"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/packages/ratelimit"
	"github.com/Rick1330/ibex-harness/packages/revocation"
	grpcserver "github.com/Rick1330/ibex-harness/services/auth/internal/grpc"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
	"github.com/Rick1330/ibex-harness/services/auth/internal/service"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/redis/go-redis/v9"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
)

// AuthGRPCFixture runs an in-process auth gRPC server for integration tests.
type AuthGRPCFixture struct {
	Addr     string
	Client   authv1.AuthServiceClient
	tokenSvc *service.TokenService
	db       *sql.DB
	cleanup  func()
}

// StartAuthGRPC starts AuthService on an ephemeral port backed by dbDSN.
func StartAuthGRPC(t testing.TB, dbDSN string) *AuthGRPCFixture {
	t.Helper()
	return startAuthGRPC(t, dbDSN, authGRPCOpts{})
}

// StartAuthGRPCWithRedis starts AuthService and PUBLISHes revocation events
// on redisClient (shared with a proxy revocation subscriber in SEC tests).
func StartAuthGRPCWithRedis(t testing.TB, dbDSN string, redisClient redis.UniversalClient) *AuthGRPCFixture {
	t.Helper()
	if redisClient == nil {
		t.Fatal("redisClient is required")
	}
	return startAuthGRPC(t, dbDSN, authGRPCOpts{redis: redisClient})
}

// StartAuthGRPCWithValidateLimiter starts AuthService with ValidateToken peer RPM.
func StartAuthGRPCWithValidateLimiter(t testing.TB, dbDSN string, limiter ratelimit.KeyedLimiter) *AuthGRPCFixture {
	t.Helper()
	if limiter == nil {
		t.Fatal("validate limiter is required")
	}
	return startAuthGRPC(t, dbDSN, authGRPCOpts{validateLimiter: limiter})
}

type authGRPCOpts struct {
	redis           redis.UniversalClient
	validateLimiter ratelimit.KeyedLimiter
}

// StartAuthGRPCWithCredentials starts AuthService with envelope credential RPCs enabled.
// masterKeyB64 must be standard base64 of 32 raw bytes (IBEX_CREDENTIALS_MASTER_KEY shape).
func StartAuthGRPCWithCredentials(t testing.TB, dbDSN, masterKeyB64 string) *AuthGRPCFixture {
	t.Helper()
	db := testutil.OpenDB(t, dbDSN)
	parts := authServeBase(t, db)
	credRepo, err := repository.NewProviderCredentialsRepository(db, parts.reg)
	if err != nil {
		t.Fatalf("NewProviderCredentialsRepository: %v", err)
	}
	credSvc, err := service.NewProviderCredentialService(credRepo, service.MasterKeyConfig{
		Encoded: masterKeyB64, KeyID: "v1",
	})
	if err != nil {
		t.Fatalf("NewProviderCredentialService: %v", err)
	}
	parts.credSvc = credSvc
	return serveAuthFixture(t, parts)
}

// StartAuthGRPCWithServiceCredentials starts AuthService connected as the
// provisioned ibex_auth capability login and authenticates the four
// API-to-AuthService methods with per-org, purpose-bound service credentials
// (ADR-0103).
func StartAuthGRPCWithServiceCredentials(t testing.TB, dbDSN string) *AuthGRPCFixture {
	t.Helper()
	testutil.ProvisionCapabilityLogins(t, dbDSN)
	db := openAuthCapabilityDB(t, dbDSN)
	parts := authServeBase(t, db)
	svcRepo, err := repository.NewServiceCredentialsRepository(db, parts.reg)
	if err != nil {
		_ = db.Close()
		t.Fatalf("NewServiceCredentialsRepository: %v", err)
	}
	svcValidator, err := token.NewServiceCredentialValidator(svcRepo)
	if err != nil {
		_ = db.Close()
		t.Fatalf("NewServiceCredentialValidator: %v", err)
	}
	parts.serviceCredValidator = svcValidator
	return serveAuthFixture(t, parts)
}

// authServeBase builds the required AuthService dependencies shared by the
// credential-enabled fixtures. serveAuthFixture owns closing parts.db.
func authServeBase(t testing.TB, db *sql.DB) authServeParts {
	t.Helper()
	reg := ibexmetrics.NewAuth(ibexmetrics.AuthConfig{ServiceName: "auth-test", DB: db})
	repo := repository.RequireTokensRepository(t, db, reg)
	agentsRepo := repository.NewAgentsRepository(db, reg)
	argon2 := integrationArgon2Params()
	return authServeParts{
		db: db, reg: reg,
		validator: mustTokenValidator(t, repo, argon2),
		tokenSvc: mustTokenService(t, tokenServiceParts{
			repo: repo, agents: agentsRepo, users: repository.NewUsersRepository(db, reg),
			argon2: argon2, publisher: revocation.NoopPublisher{},
		}),
		agentSvc: mustAgentService(t, agentsRepo),
	}
}

// openAuthCapabilityDB connects as the ibex_auth login so the fixture exercises
// the real capability-role grants, not the owner connection.
func openAuthCapabilityDB(t testing.TB, dsn string) *sql.DB {
	t.Helper()
	parsed, err := url.Parse(dsn)
	if err != nil {
		t.Fatalf("parse test DSN: %v", err)
	}
	parsed.User = url.UserPassword("ibex_auth", testutil.AuthLoginTestPassword)
	db, err := sql.Open("postgres", parsed.String())
	if err != nil {
		t.Fatalf("open ibex_auth pool: %v", err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		_ = db.Close()
		t.Fatalf("connect as ibex_auth: %v", err)
	}
	return db
}

func startAuthGRPC(t testing.TB, dbDSN string, opts authGRPCOpts) *AuthGRPCFixture {
	t.Helper()
	db := testutil.OpenDB(t, dbDSN)
	reg := ibexmetrics.NewAuth(ibexmetrics.AuthConfig{ServiceName: "auth-test", DB: db})
	repo := repository.RequireTokensRepository(t, db, reg)
	agentsRepo := repository.NewAgentsRepository(db, reg)
	argon2 := integrationArgon2Params()
	return serveAuthFixture(t, authServeParts{
		db: db, reg: reg,
		validator: mustTokenValidator(t, repo, argon2),
		tokenSvc: mustTokenService(t, tokenServiceParts{
			repo: repo, agents: agentsRepo, users: repository.NewUsersRepository(db, reg),
			argon2: argon2, publisher: revocationPublisher(t, opts.redis),
		}),
		agentSvc:        mustAgentService(t, agentsRepo),
		validateLimiter: opts.validateLimiter,
	})
}

func integrationArgon2Params() token.Argon2Params {
	if os.Getenv("IBEX_TEST_FAST_ARGON2") == "1" {
		return token.TestArgon2Params()
	}
	return token.DefaultArgon2Params()
}

type authServeParts struct {
	db                   *sql.DB
	reg                  *ibexmetrics.AuthRegistry
	validator            *token.Validator
	tokenSvc             *service.TokenService
	agentSvc             *service.AgentService
	validateLimiter      ratelimit.KeyedLimiter
	credSvc              *service.ProviderCredentialService
	serviceCredValidator *token.ServiceCredentialValidator
}

func serveAuthFixture(t testing.TB, p authServeParts) *AuthGRPCFixture {
	t.Helper()
	lis := mustListenLocal(t)
	grpcSrv := newAuthGRPCServer(t, p)
	go func() { _ = grpcSrv.Serve(lis) }()
	conn := mustDialLocal(t, lis.Addr().String())
	return &AuthGRPCFixture{
		Addr:     lis.Addr().String(),
		Client:   authv1.NewAuthServiceClient(conn),
		tokenSvc: p.tokenSvc,
		db:       p.db,
		cleanup: func() {
			p.tokenSvc.DrainPublishes()
			grpcSrv.GracefulStop()
			_ = conn.Close()
			_ = p.db.Close()
		},
	}
}

func newAuthGRPCServer(t testing.TB, p authServeParts) *grpc.Server {
	t.Helper()
	authz := grpcserver.AuthzUnaryInterceptor(p.validator)
	if p.serviceCredValidator != nil {
		authz = grpcserver.AuthzUnaryInterceptorWithServiceCredentials(p.validator, p.serviceCredValidator)
	}
	grpcSrv := grpc.NewServer( // nosemgrep: go.grpc.security.grpc-server-insecure-connection
		grpc.ChainUnaryInterceptor(
			grpcserver.MetricsUnaryInterceptor(p.reg),
			grpcserver.ValidateTokenRateLimitInterceptor(grpcserver.ValidateRateLimitOpts{
				Limiter: p.validateLimiter,
				Log:     logger.Discard("auth"),
			}),
			authz,
		))
	srv, err := grpcserver.NewServer(grpcserver.ServerDeps{
		Validator: p.validator, TokenService: p.tokenSvc, AgentService: p.agentSvc,
		CredService: p.credSvc, Metrics: p.reg, Log: logger.Discard("auth"),
	})
	if err != nil {
		t.Fatalf("grpc server init: %v", err)
	}
	authv1.RegisterAuthServiceServer(grpcSrv, srv)
	return grpcSrv
}

func mustListenLocal(t testing.TB) net.Listener {
	t.Helper()
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	return lis
}

func mustDialLocal(t testing.TB, addr string) *grpc.ClientConn {
	t.Helper()
	conn, err := grpc.NewClient(addr, grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatalf("dial: %v", err)
	}
	return conn
}

func mustTokenValidator(t testing.TB, repo *repository.TokensRepository, argon2 token.Argon2Params) *token.Validator {
	t.Helper()
	lookup, err := token.NewRepoLookup(repo)
	if err != nil {
		t.Fatalf("NewRepoLookup: %v", err)
	}
	v, err := token.NewValidator(lookup, argon2)
	if err != nil {
		t.Fatalf("NewValidator: %v", err)
	}
	return v
}

func revocationPublisher(t testing.TB, redisClient redis.UniversalClient) revocation.Publisher {
	t.Helper()
	if redisClient == nil {
		return revocation.NoopPublisher{}
	}
	pub, err := revocation.NewRedisPublisher(redisClient, logger.Discard("auth"), nil)
	if err != nil {
		t.Fatalf("revocation publisher: %v", err)
	}
	return pub
}

type tokenServiceParts struct {
	repo      *repository.TokensRepository
	agents    *repository.AgentsRepository
	users     *repository.UsersRepository
	argon2    token.Argon2Params
	publisher revocation.Publisher
}

func mustTokenService(t testing.TB, p tokenServiceParts) *service.TokenService {
	t.Helper()
	subjects, err := service.NewRepoTokenSubjects(p.agents, service.UsersFinder(p.users))
	if err != nil {
		t.Fatalf("NewRepoTokenSubjects: %v", err)
	}
	return service.NewTokenService(p.repo, p.argon2, logger.Discard("auth"), p.publisher).
		WithSubjectLookup(subjects)
}

func mustAgentService(t testing.TB, agents *repository.AgentsRepository) *service.AgentService {
	t.Helper()
	agentSvc, err := service.NewAgentService(agents)
	if err != nil {
		t.Fatalf("agent service: %v", err)
	}
	return agentSvc
}

// WaitPendingPublishes blocks until in-flight revocation PUBLISH calls finish.
func (f *AuthGRPCFixture) WaitPendingPublishes() {
	if f != nil && f.tokenSvc != nil {
		f.tokenSvc.WaitPendingPublishes()
	}
}

// CurrentUser reports the database role the fixture's AuthService pool is
// connected as.
func (f *AuthGRPCFixture) CurrentUser(t testing.TB) string {
	t.Helper()
	if f == nil || f.db == nil {
		t.Fatal("fixture has no database pool")
	}
	var user string
	if err := f.db.QueryRowContext(t.Context(), `SELECT current_user`).Scan(&user); err != nil {
		t.Fatalf("query current_user: %v", err)
	}
	return user
}

// Close stops the auth gRPC server and closes resources.
func (f *AuthGRPCFixture) Close() {
	if f.cleanup != nil {
		f.cleanup()
	}
}
