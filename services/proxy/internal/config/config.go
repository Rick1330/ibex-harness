package config

import (
	"log/slog"
	"os"
	"strings"
	"time"

	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/telemetry"
	"github.com/google/uuid"
)

const (
	defaultServiceName            = "proxy"
	defaultLogLevel               = slog.LevelInfo
	defaultPort                   = "8080"
	defaultAuthGRPCAddr           = "127.0.0.1:9091"
	defaultAuthValidateTimeout    = 50 * time.Millisecond
	defaultContextGRPCTarget      = "127.0.0.1:9092"
	defaultContextAssembleTimeout = 45 * time.Millisecond
	defaultRequestIDHeader        = "X-Request-ID"
	defaultTraceIDHeader          = "X-Trace-ID"
	defaultMaxRequestBodyBytes    = 1 * 1024 * 1024
	defaultRateLimitRPM           = 60
	defaultRateLimitGlobalRPM     = 100_000
	defaultShutdownTimeout        = 30 * time.Second
	defaultLLMMode                = envLLMModeMock
	defaultOpenAIBaseURL          = "https://api.openai.com/v1"
	defaultOpenAIRequestTimeout   = 120 * time.Second
	defaultOpenAIMaxRetries       = 3
	defaultOpenAIRetryBaseDelay   = 500 * time.Millisecond
	defaultAnthropicBaseURL       = "https://api.anthropic.com"
	defaultAnthropicTimeout       = 120 * time.Second
	defaultAnthropicMaxRetries    = 3
	defaultAnthropicRetryDelay    = 500 * time.Millisecond
	defaultAuthCacheLRUCapacity   = 5000
	defaultAuthCacheLRUMaxTTL     = 30 * time.Second
	defaultAuthCacheBloomItems    = 10000
	defaultAuthCacheBloomFPRate   = 0.001
	maxAuthCacheLRUMaxTTL         = 30 * time.Second
	defaultDirectiveCacheTTL      = 60 * time.Second
	defaultSessionCacheTTL        = 60 * time.Second
	defaultCheckpointWorkers      = 8
	defaultCheckpointQueue        = 256
	defaultSessionGetOrCreateTO   = 50 * time.Millisecond
	defaultSessionIdleTimeout     = 45 * time.Minute
	defaultSessionSweepInterval   = time.Minute
	defaultIdempotencyTTL         = 24 * time.Hour
	defaultIdempotencyRedisTO     = 50 * time.Millisecond
	defaultIdempotencyLedgerLease = 2 * time.Minute
	defaultEvidenceTimeout        = 2 * time.Second
	minEvidenceTimeout            = 100 * time.Millisecond
	maxEvidenceTimeout            = 30 * time.Second
	// minIdempotencyLedgerLease keeps lease/3 at or above the 1s heartbeat
	// floor so the first renewal can fire before the claim expires.
	minIdempotencyLedgerLease     = 3 * time.Second
	defaultBudgetReservationLease = 15 * time.Minute
	minBudgetReservationLease     = time.Minute
	maxBudgetReservationLease     = 24 * time.Hour

	envDevelopment = "development"
	envStaging     = "staging"
	envProduction  = "production"
	envLLMModeMock = "mock"
	envLLMModeLive = "live"

	EvidenceModePostResponse  = "post_response"
	EvidenceModeResponseBound = "response_bound"
)

// RateLimitConfig holds org-level and global rate limit settings (Phase 4.B.1).
type RateLimitConfig struct {
	DefaultRPM   int
	OrgOverrides map[uuid.UUID]int
	GlobalRPM    int
}

// AuthCacheConfig holds in-process bloom + LRU settings for token validation.
type AuthCacheConfig struct {
	Enabled            bool
	LRUCapacity        int
	LRUMaxTTL          time.Duration
	BloomExpectedItems uint
	BloomFPRate        float64
}

// OpenAIConfig holds OpenAI provider settings for the proxy process.
type OpenAIConfig struct {
	APIKey         string
	BaseURL        string
	RequestTimeout time.Duration
	MaxRetries     int
	RetryBaseDelay time.Duration
	// ExtraModels are comma-sourced live-mode model IDs beyond the default OpenAI allowlist.
	ExtraModels []string
}

// AnthropicConfig holds Anthropic Messages API settings for the proxy process.
type AnthropicConfig struct {
	APIKey         string
	BaseURL        string
	RequestTimeout time.Duration
	MaxRetries     int
	RetryBaseDelay time.Duration
	ExtraModels    []string
}

type Config struct {
	Environment         string
	ServiceName         string
	LogLevel            slog.Level
	Port                string
	RedisURL            string
	AuthGRPCAddr        string
	AuthValidateTimeout time.Duration
	// AuthGRPCCACertFile is the PEM CA bundle used to verify the AuthService
	// gRPC server certificate (IBEX_AUTH_GRPC_CA_FILE, ADR-0097 §4). Empty
	// selects the environment default: insecure in development, the system
	// root pool elsewhere. When set, TLS is used in every environment.
	AuthGRPCCACertFile string
	// PolicyPublicKeysJSON maps key ids to PEM-encoded AuthService policy-signing
	// public keys (IBEX_PROXY_POLICY_PUBLIC_KEYS, JSON object). Empty disables
	// the GAP-002 policy snapshot stage.
	PolicyPublicKeysJSON string
	// PolicyRevokedKeyIDs lists policy-signing key ids explicitly rejected even
	// when still present in PolicyPublicKeysJSON during rotation
	// (IBEX_PROXY_POLICY_REVOKED_KEY_IDS). Read at startup; no live propagation.
	PolicyRevokedKeyIDs []string
	// PolicyMinEpoch is the minimum accepted signing-key epoch (0 accepts any).
	PolicyMinEpoch int64
	// DeprecationsFile is the committed deprecation record read at startup
	// (IBEX_PROXY_DEPRECATIONS_FILE). Empty selects the repository default,
	// engineering/architecture-v2/contracts/deprecations.json, resolved against
	// the working directory and its ancestors; an absent record announces
	// nothing, while an unreadable or malformed one fails startup.
	DeprecationsFile       string
	ContextGRPCTarget      string
	ContextAssembleTimeout time.Duration
	// ContextGRPCServiceToken is the shared secret sent as the
	// x-ibex-context-service-token metadata entry for every context RPC
	// (ADR-0096). Secret material: never log it.
	ContextGRPCServiceToken string
	// ContextEnabled gates Assemble on the chat hot path (3.5.D.2). Default false:
	// Phase 2 directive-only injection. Independent of ContextGRPCTarget (nil client).
	ContextEnabled bool
	// ContextColocated declares that the context assembly process shares the
	// proxy's network namespace and binds a loopback IP literal, so the context
	// hop is plaintext by design (IBEX_CONTEXT_COLOCATED, ADR-0097 §4). It is the
	// only way to enable context outside development, and it does not relax the
	// loopback-target rule: a non-loopback target is still rejected.
	ContextColocated bool
	// ContextEmbedMetadata gates embedding the top-level `ibex` JSON block in
	// non-streaming chat responses (3.5.D.3). Default false: headers-only surface.
	ContextEmbedMetadata bool
	// ToolEgress is "off" or "allowlist". In allowlist mode the response pipeline refuses
	// any tool call whose function name is not in ToolAllowlist (ADR-0099, wholesale half).
	ToolEgress string
	// ToolAllowlist holds the permitted tool names. Required when ToolEgress is allowlist.
	ToolAllowlist       []string
	AuthCache           AuthCacheConfig
	MaxRequestBodyBytes int64
	RequestIDHeader     string
	TraceIDHeader       string
	ErrorDocsBase       string
	RateLimit           RateLimitConfig
	ShutdownTimeout     time.Duration
	Telemetry           telemetry.Config
	LLMMode             string
	OpenAI              OpenAIConfig
	Anthropic           AnthropicConfig
	SelfHosted          SelfHostedConfig
	Tokenizer           TokenizerConfig
	// ModelCapabilityOverlays extends BuiltInCapabilityCatalog for ExtraModels (ADR-0041).
	ModelCapabilityOverlays []provider.ModelCapability
	// Provider circuit breaker (shared defaults).
	// FAILURES/COOLDOWN apply to self-hosted consecutive mode; WINDOW/BUCKET/
	// MIN_SAMPLES/FAILURE_RATE apply to hosted OpenAI + Anthropic rolling mode.
	ProviderBreakerFailures     uint32
	ProviderBreakerCoolDown     time.Duration
	ProviderBreakerWindow       time.Duration
	ProviderBreakerBucketPeriod time.Duration
	ProviderBreakerMinSamples   uint32
	ProviderBreakerFailureRate  float64
	// MaxFallbackDepth caps policy fallback_chain hops (ADR-0077). Default 1; <1 clamps to 1.
	MaxFallbackDepth        int
	PostgresDSN             string
	DirectiveCacheTTL       time.Duration
	SessionCacheTTL         time.Duration
	CheckpointWorkers       int
	CheckpointQueue         int
	SessionGetOrCreateTO    time.Duration
	SessionIdleTimeout      time.Duration
	SessionSweepInterval    time.Duration
	ClickHouseDSN           string
	ClickHouseBatchSize     int
	ClickHouseFlushMS       int
	IdempotencyTTL          time.Duration
	IdempotencyRedisTimeout time.Duration
	// IdempotencyLedgerLease is the durable claim lease; claim heartbeats renew
	// it at max(1s, lease/3) while an owned request is in flight. Minimum 3s so
	// lease/3 is at least the 1s heartbeat floor.
	IdempotencyLedgerLease time.Duration
	// BudgetReservationLease bounds durable hard-cap holds on the proxy
	// admission path (GAP-006); sized for the longest expected provider call.
	BudgetReservationLease time.Duration
	ExtractionTurnsTTL     time.Duration
	WorkerEnqueueBaseURL   string
	WorkerEnqueueAPIToken  string
	WorkerEnqueueClaimKey  string
	// EvidenceMode selects the evidence acknowledgement boundary:
	// post_response (default, fail-open finalizer) or response_bound (synchronous
	// certified write before the chat response is committed).
	EvidenceMode string
	// EvidenceTimeout bounds the synchronous response-bound evidence write.
	EvidenceTimeout time.Duration
}

// ApplyDefaults fills zero-valued fields so httptest and partial Config literals behave like Load().
func (c *Config) ApplyDefaults() {
	c.applyIdentityDefaults()
	c.applyTransportDefaults()
	c.applyRateLimitDefaults()
	c.applyAuthCacheDefaults()
	c.applyLLMDefaults()
	c.applyTokenizerDefaults()
	c.applySessionDefaults()
	c.applyClickHouseDefaults()
	c.applyIdempotencyDefaults()
	c.applyEvidenceDefaults()
}

func (c *Config) applyEvidenceDefaults() {
	mode := strings.ToLower(strings.TrimSpace(c.EvidenceMode))
	if mode == "" {
		mode = EvidenceModePostResponse
	}
	c.EvidenceMode = mode
	// Match the ledger-lease rule: an explicitly configured env value (including
	// zero or negative) survives ApplyDefaults so Validate rejects it instead of
	// silently defaulting. An empty ambient variable counts as unset.
	if strings.TrimSpace(os.Getenv("IBEX_PROXY_EVIDENCE_TIMEOUT")) == "" {
		applyDurationDefaultZeroOnly(&c.EvidenceTimeout, defaultEvidenceTimeout)
	}
}

func (c *Config) applyIdempotencyDefaults() {
	applyDurationDefault(&c.IdempotencyTTL, defaultIdempotencyTTL)
	applyDurationDefault(&c.IdempotencyRedisTimeout, defaultIdempotencyRedisTO)
	// An explicitly configured env value (including zero or negative) survives
	// ApplyDefaults so Validate rejects it instead of silently defaulting. An
	// empty ambient variable counts as unset.
	if strings.TrimSpace(os.Getenv("IBEX_PROXY_IDEMPOTENCY_LEDGER_LEASE")) == "" {
		applyDurationDefaultZeroOnly(&c.IdempotencyLedgerLease, defaultIdempotencyLedgerLease)
	}
	applyDurationDefault(&c.BudgetReservationLease, defaultBudgetReservationLease)
}

func (c *Config) applyClickHouseDefaults() {
	applyIntDefaultZeroOnly(&c.ClickHouseBatchSize, 500)
	applyIntDefaultZeroOnly(&c.ClickHouseFlushMS, 200)
}

func (c *Config) applyIdentityDefaults() {
	if strings.TrimSpace(c.ServiceName) == "" {
		c.ServiceName = defaultServiceName
	}
	if c.LogLevel == 0 {
		c.LogLevel = defaultLogLevel
	}
}

func (c *Config) applyTransportDefaults() {
	if strings.TrimSpace(c.Port) == "" {
		c.Port = defaultPort
	}
	if strings.TrimSpace(c.AuthGRPCAddr) == "" {
		c.AuthGRPCAddr = defaultAuthGRPCAddr
	}
	if c.AuthValidateTimeout <= 0 {
		c.AuthValidateTimeout = defaultAuthValidateTimeout
	}
	c.applyContextClientDefaults()
	if c.MaxRequestBodyBytes < 1 {
		c.MaxRequestBodyBytes = defaultMaxRequestBodyBytes
	}
	if strings.TrimSpace(c.RequestIDHeader) == "" {
		c.RequestIDHeader = defaultRequestIDHeader
	}
	if strings.TrimSpace(c.TraceIDHeader) == "" {
		c.TraceIDHeader = defaultTraceIDHeader
	}
	if c.ShutdownTimeout <= 0 {
		c.ShutdownTimeout = defaultShutdownTimeout
	}
}

func (c *Config) applyContextClientDefaults() {
	// ContextGRPCTarget is not defaulted here: Load distinguishes unset (default
	// 127.0.0.1:9092) from explicitly empty (skip dial) via LookupEnv.
	if c.ContextAssembleTimeout <= 0 {
		c.ContextAssembleTimeout = defaultContextAssembleTimeout
	}
}

func (c *Config) applyRateLimitDefaults() {
	if c.RateLimit.DefaultRPM < 1 {
		c.RateLimit.DefaultRPM = defaultRateLimitRPM
	}
	if c.RateLimit.GlobalRPM < 1 {
		c.RateLimit.GlobalRPM = defaultRateLimitGlobalRPM
	}
	if c.RateLimit.OrgOverrides == nil {
		c.RateLimit.OrgOverrides = map[uuid.UUID]int{}
	}
}

func (c *Config) applySessionDefaults() {
	applyDurationDefault(&c.DirectiveCacheTTL, defaultDirectiveCacheTTL)
	applyDurationDefault(&c.SessionCacheTTL, defaultSessionCacheTTL)
	applyIntDefault(&c.CheckpointWorkers, defaultCheckpointWorkers)
	applyIntDefault(&c.CheckpointQueue, defaultCheckpointQueue)
	applyDurationDefault(&c.SessionGetOrCreateTO, defaultSessionGetOrCreateTO)
	applyDurationDefaultZeroOnly(&c.SessionIdleTimeout, defaultSessionIdleTimeout)
	applyDurationDefaultZeroOnly(&c.SessionSweepInterval, defaultSessionSweepInterval)
	if c.ExtractionTurnsTTL <= 0 {
		c.ExtractionTurnsTTL = c.SessionIdleTimeout
	}
}

// applyDurationDefault replaces non-positive durations with def (cache/timeout sanitization).
func applyDurationDefault(dst *time.Duration, def time.Duration) {
	if *dst <= 0 {
		*dst = def
	}
}

// applyDurationDefaultZeroOnly defaults only unset (zero) values so negative
// sweeper durations survive to Validate() and fail closed.
func applyDurationDefaultZeroOnly(dst *time.Duration, def time.Duration) {
	if *dst == 0 {
		*dst = def
	}
}

func applyIntDefault(dst *int, def int) {
	if *dst < 1 {
		*dst = def
	}
}

// applyIntDefaultZeroOnly defaults only unset (zero) values so explicit
// negatives survive to Validate() and fail closed.
func applyIntDefaultZeroOnly(dst *int, def int) {
	if *dst == 0 {
		*dst = def
	}
}

func (c *Config) applyAuthCacheDefaults() {
	if c.AuthCache.LRUCapacity < 1 {
		c.AuthCache.LRUCapacity = defaultAuthCacheLRUCapacity
	}
	if c.AuthCache.LRUMaxTTL <= 0 {
		c.AuthCache.LRUMaxTTL = defaultAuthCacheLRUMaxTTL
	}
	if c.AuthCache.BloomExpectedItems < 1 {
		c.AuthCache.BloomExpectedItems = defaultAuthCacheBloomItems
	}
	if c.AuthCache.BloomFPRate <= 0 || c.AuthCache.BloomFPRate >= 1 {
		c.AuthCache.BloomFPRate = defaultAuthCacheBloomFPRate
	}
}

func (c *Config) applyLLMDefaults() {
	if strings.TrimSpace(c.LLMMode) == "" {
		c.LLMMode = defaultLLMMode
	}
	c.applyOpenAIDefaults()
	c.applyAnthropicDefaults()
	c.applySelfHostedDefaults()
}

func (c *Config) applySelfHostedDefaults() {
	if c.SelfHosted.Enabled {
		c.SelfHosted.BaseURL = c.SelfHosted.NormalizeBaseURL()
	}
	applyDurationDefaultZeroOnly(&c.SelfHosted.ReadyTimeout, defaultSelfHostedReadyTimeout)
	applyDurationDefaultZeroOnly(&c.SelfHosted.ReadyPoll, defaultSelfHostedReadyInterval)
	if c.ProviderBreakerFailures == 0 {
		c.ProviderBreakerFailures = defaultBreakerFailures
	}
	if c.ProviderBreakerCoolDown <= 0 {
		c.ProviderBreakerCoolDown = defaultBreakerCoolDown
	}
	applyProviderBreakerRollingDefaults(c)
	c.SelfHosted.BreakerFailures = c.ProviderBreakerFailures
	c.SelfHosted.BreakerCoolDown = c.ProviderBreakerCoolDown
	if c.MaxFallbackDepth < 1 {
		c.MaxFallbackDepth = defaultMaxFallbackDepth
	}
}

// applyProviderBreakerRollingDefaults fills rolling knobs only when the matching
// env var is unset. Explicit non-positive values are preserved so
// circuitbreaker.New / bootstrap surfaces a configuration error.
func applyProviderBreakerRollingDefaults(c *Config) {
	defaultDurationUnlessEnv(&c.ProviderBreakerWindow, "IBEX_PROVIDER_CIRCUIT_BREAKER_WINDOW_SECONDS", defaultBreakerWindow)
	defaultDurationUnlessEnv(&c.ProviderBreakerBucketPeriod, "IBEX_PROVIDER_CIRCUIT_BREAKER_BUCKET_PERIOD_SECONDS", defaultBreakerBucketPeriod)
	defaultUint32UnlessEnv(&c.ProviderBreakerMinSamples, "IBEX_PROVIDER_CIRCUIT_BREAKER_MIN_SAMPLES", defaultBreakerMinSamples)
	defaultFloatUnlessEnv(&c.ProviderBreakerFailureRate, "IBEX_PROVIDER_CIRCUIT_BREAKER_FAILURE_RATE", defaultBreakerFailureRate)
}

func defaultDurationUnlessEnv(dst *time.Duration, env string, def time.Duration) {
	if envIsSet(env) {
		return
	}
	if *dst > 0 {
		return
	}
	*dst = def
}

func defaultUint32UnlessEnv(dst *uint32, env string, def uint32) {
	if envIsSet(env) {
		return
	}
	if *dst != 0 {
		return
	}
	*dst = def
}

func defaultFloatUnlessEnv(dst *float64, env string, def float64) {
	if envIsSet(env) {
		return
	}
	if *dst > 0 {
		return
	}
	*dst = def
}

func envIsSet(key string) bool {
	_, set := os.LookupEnv(key)
	return set
}

func (c *Config) applyOpenAIDefaults() {
	applyProviderHTTPDefaults(providerHTTPFields{
		BaseURL: &c.OpenAI.BaseURL, Timeout: &c.OpenAI.RequestTimeout,
		MaxRetries: &c.OpenAI.MaxRetries, RetryDelay: &c.OpenAI.RetryBaseDelay,
	}, providerHTTPFallback{
		BaseURL: defaultOpenAIBaseURL, Timeout: defaultOpenAIRequestTimeout,
		MaxRetries: defaultOpenAIMaxRetries, RetryDelay: defaultOpenAIRetryBaseDelay,
	})
}

func (c *Config) applyAnthropicDefaults() {
	applyProviderHTTPDefaults(providerHTTPFields{
		BaseURL: &c.Anthropic.BaseURL, Timeout: &c.Anthropic.RequestTimeout,
		MaxRetries: &c.Anthropic.MaxRetries, RetryDelay: &c.Anthropic.RetryBaseDelay,
	}, providerHTTPFallback{
		BaseURL: defaultAnthropicBaseURL, Timeout: defaultAnthropicTimeout,
		MaxRetries: defaultAnthropicMaxRetries, RetryDelay: defaultAnthropicRetryDelay,
	})
}

type providerHTTPFields struct {
	BaseURL    *string
	Timeout    *time.Duration
	MaxRetries *int
	RetryDelay *time.Duration
}

type providerHTTPFallback struct {
	BaseURL    string
	Timeout    time.Duration
	MaxRetries int
	RetryDelay time.Duration
}

func applyProviderHTTPDefaults(fields providerHTTPFields, fallback providerHTTPFallback) {
	if strings.TrimSpace(*fields.BaseURL) == "" {
		*fields.BaseURL = fallback.BaseURL
	}
	if *fields.Timeout <= 0 {
		*fields.Timeout = fallback.Timeout
	}
	*fields.MaxRetries = normalizeRetryCount(*fields.MaxRetries, fallback.MaxRetries)
	if *fields.RetryDelay <= 0 {
		*fields.RetryDelay = fallback.RetryDelay
	}
}

func normalizeRetryCount(current, fallback int) int {
	if current < 0 {
		return 0
	}
	if current == 0 {
		return fallback
	}
	return current
}
