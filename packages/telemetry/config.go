// Package telemetry initialises OpenTelemetry providers for IBEX services.
package telemetry

// Config holds OTel provider configuration loaded from environment variables.
type Config struct {
	ServiceName    string
	ServiceVersion string
	Environment    string
	OTLPEndpoint   string
	SampleRatio    float64

	// OTLPTLS is true when the endpoint used an https:// URL and export must
	// use TLS. Manual Config values default to false (cleartext).
	OTLPTLS bool

	tlsEnv otlpTLSEnv
}
