package telemetry

import (
	"errors"
	"fmt"
	"net"
	"net/url"
	"os"
	"strconv"
	"strings"
)

const defaultSampleRatio = 0.01

// ConfigFromEnv builds Config from standard OTEL_* environment variables.
// serviceName and environment are IBEX fallbacks when OTEL-specific vars are unset.
func ConfigFromEnv(serviceName, environment string) (Config, error) {
	name, err := resolveServiceName(serviceName)
	if err != nil {
		return Config{}, err
	}

	ratio, err := parseSampleRatioFromEnv()
	if err != nil {
		return Config{}, err
	}

	endpoint, useTLS, err := parseOTLPEndpoint(os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT"))
	if err != nil {
		return Config{}, err
	}

	tlsEnv, err := resolveTLSEnv()
	if err != nil {
		return Config{}, err
	}

	return Config{
		ServiceName:    name,
		ServiceVersion: envDefault("OTEL_SERVICE_VERSION", "dev"),
		Environment:    resolveDeploymentEnvironment(environment),
		OTLPEndpoint:   endpoint,
		SampleRatio:    ratio,
		OTLPTLS:        useTLS,
		tlsEnv:         tlsEnv,
	}, nil
}

// parseOTLPEndpoint accepts host:port, http://host:port[/path], and
// https://host:port[/path]. Port is required in every form. It normalizes
// supported endpoints to host:port and reports whether https:// requires TLS.
// Unsupported schemes and malformed authorities return an error instead of
// being silently stripped.
func parseOTLPEndpoint(raw string) (string, bool, error) {
	ep := strings.TrimSpace(raw)
	if ep == "" {
		return "", false, nil
	}
	if strings.Contains(ep, "://") {
		return parseOTLPEndpointURL(ep)
	}
	if i := strings.Index(ep, "/"); i >= 0 {
		ep = strings.TrimSpace(ep[:i])
	}
	host, port, err := splitEndpointHostPort(ep)
	if err != nil {
		return "", false, fmt.Errorf("OTEL_EXPORTER_OTLP_ENDPOINT: %w", err)
	}
	return net.JoinHostPort(host, port), false, nil
}

func parseOTLPEndpointURL(raw string) (string, bool, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return "", false, errors.New("OTEL_EXPORTER_OTLP_ENDPOINT: malformed URL")
	}
	scheme := strings.ToLower(u.Scheme)
	if scheme != "http" && scheme != "https" {
		return "", false, fmt.Errorf("OTEL_EXPORTER_OTLP_ENDPOINT: unsupported scheme %q; expected http or https", u.Scheme)
	}
	if u.User != nil {
		return "", false, errors.New("OTEL_EXPORTER_OTLP_ENDPOINT: URL userinfo is not supported; use OTEL_EXPORTER_OTLP_HEADERS")
	}
	host, port, err := validateEndpointHostPort(u.Hostname(), u.Port())
	if err != nil {
		return "", false, fmt.Errorf("OTEL_EXPORTER_OTLP_ENDPOINT: %w", err)
	}
	return net.JoinHostPort(host, port), scheme == "https", nil
}

func splitEndpointHostPort(ep string) (string, string, error) {
	if ep == "" {
		return "", "", errors.New("missing host:port")
	}
	host, port, err := net.SplitHostPort(ep)
	if err != nil {
		return "", "", errors.New("expected host:port")
	}
	return validateEndpointHostPort(host, port)
}

func validateEndpointHostPort(host, port string) (string, string, error) {
	host, err := validateEndpointHost(host)
	if err != nil {
		return "", "", err
	}
	port, err = validateEndpointPort(port)
	if err != nil {
		return "", "", err
	}
	return host, port, nil
}

func validateEndpointHost(host string) (string, error) {
	host = strings.TrimSpace(host)
	if host == "" {
		return "", errors.New("missing host")
	}
	if strings.ContainsAny(host, "/\\@ \t\r\n") {
		return "", errors.New("invalid host")
	}
	return host, nil
}

func validateEndpointPort(port string) (string, error) {
	if port == "" {
		return "", errors.New("missing port")
	}
	if !isASCIIDigits(port) {
		return "", errors.New("invalid port")
	}
	n, err := strconv.Atoi(port)
	if err != nil {
		return "", errors.New("port must be 1-65535")
	}
	if n < 1 || n > 65535 {
		return "", errors.New("port must be 1-65535")
	}
	return strconv.Itoa(n), nil
}

func isASCIIDigits(s string) bool {
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func resolveServiceName(fallback string) (string, error) {
	name := envDefault("OTEL_SERVICE_NAME", strings.TrimSpace(fallback))
	if name == "" {
		return "", fmt.Errorf("OTEL_SERVICE_NAME or IBEX_SERVICE_NAME is required")
	}
	return name, nil
}

func resolveDeploymentEnvironment(fallback string) string {
	env := envDefault("OTEL_DEPLOYMENT_ENVIRONMENT", strings.TrimSpace(fallback))
	if env == "" {
		return "development"
	}
	return env
}

func parseSampleRatioFromEnv() (float64, error) {
	v := strings.TrimSpace(os.Getenv("OTEL_SAMPLE_RATIO"))
	if v == "" {
		return defaultSampleRatio, nil
	}

	parsed, err := strconv.ParseFloat(v, 64)
	if err != nil {
		return 0, fmt.Errorf("OTEL_SAMPLE_RATIO must be a float between 0 and 1")
	}
	if parsed < 0 || parsed > 1 {
		return 0, fmt.Errorf("OTEL_SAMPLE_RATIO must be a float between 0 and 1")
	}
	return parsed, nil
}

func envDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}
