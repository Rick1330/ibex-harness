package config

import (
	"fmt"
	"log/slog"
	"os"
	"strings"
	"time"

	ibexconfig "github.com/Rick1330/ibex-harness/packages/config"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

const (
	defaultPollInterval     = 2 * time.Second
	defaultBatchSize        = 32
	defaultMaxAttempts      = 8
	defaultRecoverAfter     = 60 * time.Second
	defaultOperationTimeout = 30 * time.Second
	defaultErrorBackoff     = 5 * time.Second
	defaultShutdownTimeout  = 30 * time.Second

	minPollInterval     = 500 * time.Millisecond
	maxPollInterval     = 5 * time.Minute
	minBatchSize        = 1
	maxBatchSize        = 256
	minMaxAttempts      = 1
	maxMaxAttempts      = 100
	minRecoverAfter     = time.Second
	maxRecoverAfter     = time.Hour
	minOperationTimeout = time.Second
	maxOperationTimeout = 5 * time.Minute
	minErrorBackoff     = 500 * time.Millisecond
	maxErrorBackoff     = time.Minute
)

type envConfig struct {
	Environment        string            `env:"IBEX_ENV"`
	ServiceName        string            `env:"IBEX_SERVICE_NAME" envDefault:"relay"`
	LogLevel           string            `env:"IBEX_LOG_LEVEL" envDefault:"INFO"`
	Port               string            `env:"IBEX_PORT" envDefault:"8081"`
	Enabled            string            `env:"IBEX_RELAY_ENABLED" envDefault:"false"`
	PostgresDSN        ibexconfig.Secret `env:"IBEX_RELAY_POSTGRES_DSN" secret:"true"`
	ClickHouseDSN      ibexconfig.Secret `env:"IBEX_RELAY_CLICKHOUSE_DSN" secret:"true"`
	PollInterval       time.Duration     `env:"IBEX_RELAY_POLL_INTERVAL"`
	BatchSize          int               `env:"IBEX_RELAY_BATCH_SIZE"`
	MaxAttempts        int               `env:"IBEX_RELAY_MAX_ATTEMPTS"`
	RecoverAfter       time.Duration     `env:"IBEX_RELAY_RECOVER_AFTER"`
	OperationTimeout   time.Duration     `env:"IBEX_RELAY_OPERATION_TIMEOUT"`
	ErrorBackoff       time.Duration     `env:"IBEX_RELAY_ERROR_BACKOFF"`
	ShutdownTimeoutRaw string            `env:"IBEX_SHUTDOWN_TIMEOUT"`
	AllowedOrgIDsRaw   string            `env:"IBEX_RELAY_ALLOWED_ORG_IDS"`
	AllowedAgentIDsRaw string            `env:"IBEX_RELAY_ALLOWED_AGENT_IDS"`
}

func loadEnvConfig() (envConfig, error) {
	if err := requireExplicitEnvironment(); err != nil {
		return envConfig{}, err
	}
	return ibexconfig.Load[envConfig]()
}

func requireExplicitEnvironment() error {
	raw, ok := os.LookupEnv("IBEX_ENV")
	if !ok {
		return fmt.Errorf("IBEX_ENV must be set explicitly to development, staging, or production")
	}
	switch strings.TrimSpace(raw) {
	case "development", "staging", "production":
		return nil
	default:
		return fmt.Errorf("IBEX_ENV must be set explicitly to development, staging, or production")
	}
}

func buildConfig(envCfg envConfig) (Config, error) {
	level, err := parseLogLevel(envCfg.LogLevel)
	if err != nil {
		return Config{}, err
	}
	enabled, err := parseEnabledFlag(envCfg.Enabled, false)
	if err != nil {
		return Config{}, fmt.Errorf("IBEX_RELAY_ENABLED must be true or false: %w", err)
	}
	shutdownTimeout, err := ibexconfig.ParseShutdownTimeout(envCfg.ShutdownTimeoutRaw, defaultShutdownTimeout)
	if err != nil {
		return Config{}, err
	}
	allowedOrgIDs, allowedAgentIDs, err := parseAllowlists(envCfg)
	if err != nil {
		return Config{}, err
	}
	cfg := Config{
		Environment:      envCfg.Environment,
		ServiceName:      envCfg.ServiceName,
		LogLevel:         level,
		Port:             envCfg.Port,
		Enabled:          enabled,
		PostgresDSN:      envCfg.PostgresDSN,
		ClickHouseDSN:    envCfg.ClickHouseDSN,
		PollInterval:     withDefaultDuration(envCfg.PollInterval, defaultPollInterval),
		BatchSize:        withDefaultInt(envCfg.BatchSize, defaultBatchSize),
		MaxAttempts:      withDefaultInt(envCfg.MaxAttempts, defaultMaxAttempts),
		RecoverAfter:     withDefaultDuration(envCfg.RecoverAfter, defaultRecoverAfter),
		OperationTimeout: withDefaultDuration(envCfg.OperationTimeout, defaultOperationTimeout),
		ErrorBackoff:     withDefaultDuration(envCfg.ErrorBackoff, defaultErrorBackoff),
		ShutdownTimeout:  shutdownTimeout,
		AllowedOrgIDs:    allowedOrgIDs,
		AllowedAgentIDs:  allowedAgentIDs,
	}
	if err := validateConfig(cfg); err != nil {
		return Config{}, err
	}
	return cfg, nil
}

func validateConfig(cfg Config) error {
	if err := validateBounds(cfg); err != nil {
		return err
	}
	if err := validateEnabledDependencies(cfg); err != nil {
		return err
	}
	return validateAllowlistPresence(cfg)
}

// parseAllowlists parses both relay allowlists, failing closed on the first
// invalid list.
func parseAllowlists(envCfg envConfig) ([]uuid.UUID, []uuid.UUID, error) {
	orgIDs, err := parseAllowlistUUIDs("IBEX_RELAY_ALLOWED_ORG_IDS", envCfg.AllowedOrgIDsRaw)
	if err != nil {
		return nil, nil, err
	}
	agentIDs, err := parseAllowlistUUIDs("IBEX_RELAY_ALLOWED_AGENT_IDS", envCfg.AllowedAgentIDsRaw)
	if err != nil {
		return nil, nil, err
	}
	return orgIDs, agentIDs, nil
}

// parseAllowlistUUIDs parses a comma-separated canonical UUID list. Empty raw
// input yields nil so the disabled default stays empty; any present value is
// validated even while the relay is disabled.
func parseAllowlistUUIDs(envName, raw string) ([]uuid.UUID, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return nil, nil
	}
	parts := strings.Split(trimmed, ",")
	if len(parts) > evidenceoutbox.MaxRelayAllowlistEntries {
		return nil, fmt.Errorf("%s must contain between 1 and %d ids",
			envName, evidenceoutbox.MaxRelayAllowlistEntries)
	}
	ids := make([]uuid.UUID, 0, len(parts))
	seen := make(map[uuid.UUID]struct{}, len(parts))
	for i, part := range parts {
		parsed, err := parseAllowlistEntry(envName, i, strings.TrimSpace(part), seen)
		if err != nil {
			return nil, err
		}
		seen[parsed] = struct{}{}
		ids = append(ids, parsed)
	}
	return ids, nil
}

// parseAllowlistEntry validates one canonical, non-nil, unique UUID token.
func parseAllowlistEntry(envName string, index int, token string, seen map[uuid.UUID]struct{}) (uuid.UUID, error) {
	if token == "" {
		return uuid.Nil, fmt.Errorf("%s element %d must not be empty", envName, index)
	}
	parsed, err := uuid.Parse(token)
	if err != nil {
		return uuid.Nil, fmt.Errorf("%s element %d is not a valid UUID", envName, index)
	}
	if token != parsed.String() {
		return uuid.Nil, fmt.Errorf("%s element %d must be a canonical lower-case hyphenated UUID", envName, index)
	}
	if parsed == uuid.Nil {
		return uuid.Nil, fmt.Errorf("%s element %d must not be the nil UUID", envName, index)
	}
	if _, dup := seen[parsed]; dup {
		return uuid.Nil, fmt.Errorf("%s element %d duplicates %s", envName, index, parsed)
	}
	return parsed, nil
}

func validateAllowlistPresence(cfg Config) error {
	hasOrg := len(cfg.AllowedOrgIDs) > 0
	hasAgent := len(cfg.AllowedAgentIDs) > 0
	if cfg.Enabled {
		if !hasOrg {
			return fmt.Errorf("IBEX_RELAY_ALLOWED_ORG_IDS is required when IBEX_RELAY_ENABLED=true")
		}
		if !hasAgent {
			return fmt.Errorf("IBEX_RELAY_ALLOWED_AGENT_IDS is required when IBEX_RELAY_ENABLED=true")
		}
		return nil
	}
	if hasOrg == hasAgent {
		return nil
	}
	if !hasOrg {
		return fmt.Errorf("IBEX_RELAY_ALLOWED_ORG_IDS must be set when IBEX_RELAY_ALLOWED_AGENT_IDS is set")
	}
	return fmt.Errorf("IBEX_RELAY_ALLOWED_AGENT_IDS must be set when IBEX_RELAY_ALLOWED_ORG_IDS is set")
}

func validateBounds(cfg Config) error {
	if err := validateCountBounds(cfg); err != nil {
		return err
	}
	return validateDurationBounds(cfg)
}

func validateCountBounds(cfg Config) error {
	if cfg.BatchSize < minBatchSize || cfg.BatchSize > maxBatchSize {
		return fmt.Errorf("IBEX_RELAY_BATCH_SIZE must be between %d and %d", minBatchSize, maxBatchSize)
	}
	if cfg.MaxAttempts < minMaxAttempts || cfg.MaxAttempts > maxMaxAttempts {
		return fmt.Errorf("IBEX_RELAY_MAX_ATTEMPTS must be between %d and %d", minMaxAttempts, maxMaxAttempts)
	}
	return nil
}

// durationBound pairs an env-var name and its configured value with the
// inclusive range the relay accepts.
type durationBound struct {
	env   string
	value time.Duration
	min   time.Duration
	max   time.Duration
}

func validateDurationBounds(cfg Config) error {
	bounds := []durationBound{
		{"IBEX_RELAY_POLL_INTERVAL", cfg.PollInterval, minPollInterval, maxPollInterval},
		{"IBEX_RELAY_RECOVER_AFTER", cfg.RecoverAfter, minRecoverAfter, maxRecoverAfter},
		{"IBEX_RELAY_OPERATION_TIMEOUT", cfg.OperationTimeout, minOperationTimeout, maxOperationTimeout},
		{"IBEX_RELAY_ERROR_BACKOFF", cfg.ErrorBackoff, minErrorBackoff, maxErrorBackoff},
	}
	for _, b := range bounds {
		if b.value < b.min || b.value > b.max {
			return fmt.Errorf("%s must be between %s and %s", b.env, b.min, b.max)
		}
	}
	return nil
}

func validateEnabledDependencies(cfg Config) error {
	if !cfg.Enabled {
		return nil
	}
	if strings.TrimSpace(cfg.PostgresDSN.String()) == "" {
		return fmt.Errorf("IBEX_RELAY_POSTGRES_DSN is required when IBEX_RELAY_ENABLED=true")
	}
	if strings.TrimSpace(cfg.ClickHouseDSN.String()) == "" {
		return fmt.Errorf("IBEX_RELAY_CLICKHOUSE_DSN is required when IBEX_RELAY_ENABLED=true")
	}
	return nil
}

func parseLogLevel(value string) (slog.Level, error) {
	switch strings.ToUpper(strings.TrimSpace(value)) {
	case "DEBUG":
		return slog.LevelDebug, nil
	case "INFO":
		return slog.LevelInfo, nil
	case "WARN", "WARNING":
		return slog.LevelWarn, nil
	case "ERROR":
		return slog.LevelError, nil
	default:
		return 0, fmt.Errorf("IBEX_LOG_LEVEL must be DEBUG, INFO, WARN, or ERROR")
	}
}

func parseEnabledFlag(raw string, defaultVal bool) (bool, error) {
	v := strings.TrimSpace(strings.ToLower(raw))
	if v == "" {
		return defaultVal, nil
	}
	switch v {
	case "1", "true", "yes", "on":
		return true, nil
	case "0", "false", "no", "off":
		return false, nil
	default:
		return false, fmt.Errorf("must be true or false")
	}
}

func withDefaultDuration(v, def time.Duration) time.Duration {
	if v == 0 {
		return def
	}
	return v
}

func withDefaultInt(v, def int) int {
	if v == 0 {
		return def
	}
	return v
}
