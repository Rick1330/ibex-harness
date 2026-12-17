package telemetry

import (
	"context"

	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	sdkmetric "go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/credentials/insecure"
)

func newTraceProvider(ctx context.Context, res *resource.Resource, cfg Config) (*sdktrace.TracerProvider, func(context.Context) error, error) {
	opts := []sdktrace.TracerProviderOption{
		sdktrace.WithResource(res),
		sdktrace.WithSampler(parentBasedSampler(cfg.SampleRatio)),
	}
	var shutdown func(context.Context) error
	if cfg.OTLPEndpoint != "" {
		expOpts, err := traceExporterOptions(cfg)
		if err != nil {
			return nil, nil, err
		}
		exp, err := otlptracegrpc.New(ctx, expOpts...)
		if err != nil {
			return nil, nil, err
		}
		shutdown = exp.Shutdown
		opts = append(opts, sdktrace.WithBatcher(exp))
	}
	return sdktrace.NewTracerProvider(opts...), shutdown, nil
}

// traceExporterOptions makes the endpoint scheme authoritative over OTel's
// environment-derived transport settings. Explicit TLS credentials outrank
// OTEL_EXPORTER_OTLP[_TRACES]_INSECURE; the cleartext dial credentials override
// any certificate loaded from OTEL_EXPORTER_OTLP[_TRACES]_CERTIFICATE.
func traceExporterOptions(cfg Config) ([]otlptracegrpc.Option, error) {
	opts := []otlptracegrpc.Option{otlptracegrpc.WithEndpoint(cfg.OTLPEndpoint)}
	if cfg.OTLPTLS {
		tlsCfg, err := clientTLSConfig(cfg)
		if err != nil {
			return nil, err
		}
		return append(opts, otlptracegrpc.WithTLSCredentials(credentials.NewTLS(tlsCfg))), nil
	}
	return append(opts,
		// nosemgrep: go.grpc.security.grpc-client-insecure-connection.grpc-client-insecure-connection, go.grpc.tls.grpc-client-new-insecure-connection.grpc-client-new-insecure-connection -- cleartext is the explicit transport contract for http:// and schemeless OTLP endpoints; https uses WithTLSCredentials above.
		otlptracegrpc.WithInsecure(),
		// nosemgrep: go.grpc.security.grpc-client-insecure-connection.grpc-client-insecure-connection, go.grpc.tls.grpc-client-new-insecure-connection.grpc-client-new-insecure-connection -- cleartext is the explicit transport contract for http:// and schemeless OTLP endpoints; https uses WithTLSCredentials above.
		otlptracegrpc.WithDialOption(grpc.WithTransportCredentials(insecure.NewCredentials())),
	), nil
}

func newMeterProvider(ctx context.Context, res *resource.Resource, cfg Config) (*sdkmetric.MeterProvider, func(context.Context) error, error) {
	// IBEX application metrics are Prometheus-pull (/metrics). OTLP metric export is
	// intentionally disabled so a traces-only collector (Tempo) is not probed for
	// MetricsService. Keep a MeterProvider for API completeness / future bridges.
	_ = ctx
	_ = cfg
	return sdkmetric.NewMeterProvider(sdkmetric.WithResource(res)), nil, nil
}
