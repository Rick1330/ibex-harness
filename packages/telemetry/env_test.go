package telemetry_test

import (
	"testing"

	"github.com/Rick1330/ibex-harness/packages/telemetry"
)

func TestConfigFromEnv_defaults(t *testing.T) {
	t.Setenv("OTEL_SERVICE_NAME", "")
	t.Setenv("OTEL_SERVICE_VERSION", "")
	t.Setenv("OTEL_DEPLOYMENT_ENVIRONMENT", "")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
	t.Setenv("OTEL_SAMPLE_RATIO", "")

	cfg, err := telemetry.ConfigFromEnv("proxy", "staging")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if cfg.ServiceName != "proxy" || cfg.Environment != "staging" {
		t.Fatalf("cfg: %+v", cfg)
	}
	if cfg.SampleRatio != 0.01 {
		t.Fatalf("sample ratio: %f", cfg.SampleRatio)
	}
}

func TestConfigFromEnv_overrides(t *testing.T) {
	t.Setenv("OTEL_SERVICE_NAME", "otel-proxy")
	t.Setenv("OTEL_SERVICE_VERSION", "1.2.3")
	t.Setenv("OTEL_DEPLOYMENT_ENVIRONMENT", "production")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "collector:4317")
	t.Setenv("OTEL_SAMPLE_RATIO", "0.5")

	cfg, err := telemetry.ConfigFromEnv("ignored", "ignored")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if cfg.ServiceName != "otel-proxy" || cfg.ServiceVersion != "1.2.3" {
		t.Fatalf("service: %+v", cfg)
	}
	if cfg.Environment != "production" || cfg.OTLPEndpoint != "collector:4317" {
		t.Fatalf("env/endpoint: %+v", cfg)
	}
	if cfg.SampleRatio != 0.5 {
		t.Fatalf("ratio: %f", cfg.SampleRatio)
	}
}

func TestConfigFromEnv_stripsOTLPScheme(t *testing.T) {
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4317")
	cfg, err := telemetry.ConfigFromEnv("proxy", "development")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if cfg.OTLPEndpoint != "127.0.0.1:4317" {
		t.Fatalf("endpoint: %q", cfg.OTLPEndpoint)
	}
}

func TestConfigFromEnv_missingServiceName(t *testing.T) {
	t.Setenv("OTEL_SERVICE_NAME", "")
	_, err := telemetry.ConfigFromEnv("", "")
	if err == nil {
		t.Fatal("expected error")
	}
}

func TestConfigFromEnv_invalidSampleRatio(t *testing.T) {
	t.Setenv("OTEL_SERVICE_NAME", "proxy")

	tests := []struct {
		name  string
		ratio string
	}{
		{name: "above one", ratio: "2"},
		{name: "not a float", ratio: "not-a-float"},
	}

	for _, tc := range tests {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("OTEL_SAMPLE_RATIO", tc.ratio)
			_, err := telemetry.ConfigFromEnv("proxy", "development")
			if err == nil {
				t.Fatal("expected error")
			}
		})
	}
}

func clearOTLPEnv(t *testing.T) {
	t.Helper()
	for _, key := range []string{
		"OTEL_SERVICE_NAME",
		"OTEL_SERVICE_VERSION",
		"OTEL_DEPLOYMENT_ENVIRONMENT",
		"OTEL_EXPORTER_OTLP_ENDPOINT",
		"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
		"OTEL_SAMPLE_RATIO",
		"OTEL_EXPORTER_OTLP_INSECURE",
		"OTEL_EXPORTER_OTLP_TRACES_INSECURE",
		"OTEL_EXPORTER_OTLP_CERTIFICATE",
		"OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE",
		"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE",
		"OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE",
		"OTEL_EXPORTER_OTLP_CLIENT_KEY",
		"OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY",
		"OTEL_EXPORTER_OTLP_HEADERS",
		"OTEL_EXPORTER_OTLP_TRACES_HEADERS",
		"OTEL_EXPORTER_OTLP_TIMEOUT",
		"OTEL_EXPORTER_OTLP_TRACES_TIMEOUT",
		"OTEL_EXPORTER_OTLP_COMPRESSION",
		"OTEL_EXPORTER_OTLP_TRACES_COMPRESSION",
		"OTEL_EXPORTER_OTLP_PROTOCOL",
		"OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
	} {
		t.Setenv(key, "")
	}
}

type endpointSchemeCase struct {
	name     string
	endpoint string
	want     string
	wantTLS  bool
	wantErr  bool
}

func TestConfigFromEnv_endpointSchemes(t *testing.T) {
	cases := []endpointSchemeCase{
		{name: "https URL", endpoint: "https://collector.example:4317/v1/traces", want: "collector.example:4317", wantTLS: true},
		{name: "https uppercase scheme", endpoint: "HTTPS://collector.example:4317", want: "collector.example:4317", wantTLS: true},
		{name: "https IPv6", endpoint: "https://[::1]:4317", want: "[::1]:4317", wantTLS: true},
		{name: "http URL", endpoint: "http://127.0.0.1:4317", want: "127.0.0.1:4317"},
		{name: "http uppercase scheme", endpoint: "HTTP://collector.example:4317", want: "collector.example:4317"},
		{name: "http URL with path", endpoint: "http://127.0.0.1:4317/custom", want: "127.0.0.1:4317"},
		{name: "http IPv6", endpoint: "http://[::1]:4317/path", want: "[::1]:4317"},
		{name: "schemeless host port", endpoint: "collector:4317", want: "collector:4317"},
		{name: "schemeless IPv6", endpoint: "[::1]:4317", want: "[::1]:4317"},
		{name: "schemeless with path", endpoint: "collector:4317/ignored", want: "collector:4317"},
		{name: "schemeless normalized port", endpoint: "collector:04317", want: "collector:4317"},
		{name: "minimum port", endpoint: "collector:1", want: "collector:1"},
		{name: "maximum port", endpoint: "collector:65535", want: "collector:65535"},
		{name: "empty", endpoint: "", want: ""},
		{name: "whitespace", endpoint: "   ", want: ""},
		{name: "https missing host", endpoint: "https://:4317", wantErr: true},
		{name: "https missing port", endpoint: "https://collector.example", wantErr: true},
		{name: "https trailing colon", endpoint: "https://collector.example:", wantErr: true},
		{name: "http nonnumeric port", endpoint: "http://collector.example:abc", wantErr: true},
		{name: "https port out of range", endpoint: "https://collector.example:70000", wantErr: true},
		{name: "port zero", endpoint: "collector:0", wantErr: true},
		{name: "schemeless missing port", endpoint: "collector", wantErr: true},
		{name: "host with space", endpoint: "bad host:4317", wantErr: true},
		{name: "host with backslash", endpoint: "collector\\bad:4317", wantErr: true},
		{name: "oversized numeric port", endpoint: "collector:99999999999999999999999999999", wantErr: true},
		{name: "missing host", endpoint: ":4317", wantErr: true},
		{name: "unsupported ftp scheme", endpoint: "ftp://collector.example:4317", wantErr: true},
		{name: "unsupported grpc scheme", endpoint: "grpc://collector.example:4317", wantErr: true},
		{name: "malformed IPv6 URL", endpoint: "https://[::1:4317", wantErr: true},
		{name: "URL userinfo", endpoint: "https://user:pass@collector.example:4317", wantErr: true},
		{name: "single slash scheme typo", endpoint: "https:/collector.example:4317", wantErr: true},
		{name: "http scoped IPv6", endpoint: "http://[fe80::1%25eth0]:4317", want: "[fe80::1%25eth0]:4317"},
		{name: "https scoped IPv6", endpoint: "https://[fe80::1%25eth0]:4317/v1/traces", want: "[fe80::1%25eth0]:4317", wantTLS: true},
		{name: "schemeless scoped IPv6", endpoint: "[fe80::1%25eth0]:4317", want: "[fe80::1%25eth0]:4317"},
		{name: "invalid host query delimiter", endpoint: "collector?:4317", wantErr: true},
		{name: "invalid host fragment delimiter", endpoint: "collector#x:4317", wantErr: true},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runEndpointSchemeCase(t, tc)
		})
	}
}

func runEndpointSchemeCase(t *testing.T, tc endpointSchemeCase) {
	t.Helper()
	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", tc.endpoint)

	cfg, err := telemetry.ConfigFromEnv("proxy", "development")
	if tc.wantErr {
		assertEndpointSchemeError(t, cfg, err, tc.endpoint)
		return
	}
	if err != nil {
		t.Fatalf("ConfigFromEnv(%q): %v", tc.endpoint, err)
	}
	if cfg.OTLPEndpoint != tc.want || cfg.OTLPTLS != tc.wantTLS {
		t.Fatalf("ConfigFromEnv(%q) = endpoint %q TLS %v, want %q %v", tc.endpoint, cfg.OTLPEndpoint, cfg.OTLPTLS, tc.want, tc.wantTLS)
	}
}

func assertEndpointSchemeError(t *testing.T, cfg telemetry.Config, err error, endpoint string) {
	t.Helper()
	if err == nil {
		t.Fatalf("ConfigFromEnv(%q) succeeded, want error", endpoint)
	}
	if cfg != (telemetry.Config{}) {
		t.Fatalf("ConfigFromEnv(%q) returned non-zero config on error: %+v", endpoint, cfg)
	}
}
