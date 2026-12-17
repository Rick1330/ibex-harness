package telemetry_test

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"net"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/telemetry"
	coltracepb "go.opentelemetry.io/proto/otlp/collector/trace/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
)

type testTraceService struct {
	coltracepb.UnimplementedTraceServiceServer
	exports atomic.Int64
}

func (s *testTraceService) Export(context.Context, *coltracepb.ExportTraceServiceRequest) (*coltracepb.ExportTraceServiceResponse, error) {
	s.exports.Add(1)
	return &coltracepb.ExportTraceServiceResponse{}, nil
}

type testCollector struct {
	svc *testTraceService
}

func (c *testCollector) count() int64 {
	return c.svc.exports.Load()
}

func startTestCollector(t *testing.T, serverCert *tls.Certificate, clientCAs *x509.CertPool) (*testCollector, string) {
	t.Helper()
	if serverCert == nil {
		return startTestCollectorWithTLS(t, nil)
	}
	tlsCfg := &tls.Config{
		Certificates: []tls.Certificate{*serverCert},
		MinVersion:   tls.VersionTLS12,
	}
	if clientCAs != nil {
		tlsCfg.ClientAuth = tls.RequireAndVerifyClientCert
		tlsCfg.ClientCAs = clientCAs
	}
	return startTestCollectorWithTLS(t, tlsCfg)
}

func startTestCollectorWithTLS(t *testing.T, tlsCfg *tls.Config) (*testCollector, string) {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	var opts []grpc.ServerOption
	if tlsCfg != nil {
		opts = append(opts, grpc.Creds(credentials.NewTLS(tlsCfg)))
	}
	srv := grpc.NewServer(opts...)
	svc := &testTraceService{}
	coltracepb.RegisterTraceServiceServer(srv, svc)
	go func() {
		_ = srv.Serve(ln)
	}()
	t.Cleanup(srv.Stop)
	return &testCollector{svc: svc}, ln.Addr().String()
}

func exportOneSpan(t *testing.T, cfg telemetry.Config) error {
	t.Helper()
	initCtx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	providers, err := telemetry.Init(initCtx, cfg)
	if err != nil {
		return err
	}
	defer func() {
		shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer shutdownCancel()
		_ = providers.Shutdown(shutdownCtx)
	}()
	_, span := providers.TracerProvider.Tracer("transport-test").Start(initCtx, "test-span")
	span.End()
	flushCtx, flushCancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer flushCancel()
	return providers.TracerProvider.ForceFlush(flushCtx)
}

func httpsLoopbackEndpoint(t *testing.T, addr string) string {
	t.Helper()
	host, port, err := net.SplitHostPort(addr)
	if err != nil {
		t.Fatalf("split collector address %q: %v", addr, err)
	}
	if host != "127.0.0.1" {
		t.Fatalf("collector listens on %q, want 127.0.0.1", host)
	}
	return "https://127.0.0.1:" + port
}

func traceExporterConfigFromEnv(t *testing.T, endpoint, timeout string, env map[string]string) telemetry.Config {
	t.Helper()
	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_TIMEOUT", timeout)
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)
	for key, value := range env {
		t.Setenv(key, value)
	}
	cfg, err := telemetry.ConfigFromEnv("proxy", "test")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if !cfg.OTLPTLS {
		t.Fatal("https endpoint must set OTLPTLS")
	}
	cfg.SampleRatio = 1
	return cfg
}

func assertExportFailsWithNoSpans(t *testing.T, collector *testCollector, cfg telemetry.Config) {
	t.Helper()
	before := collector.count()
	if err := exportOneSpan(t, cfg); err == nil {
		t.Fatal("export succeeded, want error")
	}
	if delta := collector.count() - before; delta != 0 {
		t.Fatalf("collector received %d export(s), want 0", delta)
	}
}

type transportSchemeCase struct {
	name           string
	endpoint       string
	manualEndpoint string
	env            map[string]string
	wantTLS        bool
}

type transportTestCollectors struct {
	plain     *testCollector
	plainAddr string
	secure    *testCollector
	tlsAddr   string
}

type transportCounts struct {
	plain  int64
	secure int64
}

func startTransportCollectors(t *testing.T, pki testPKI) transportTestCollectors {
	t.Helper()
	plain, plainAddr := startTestCollector(t, nil, nil)
	secure, tlsAddr := startTestCollector(t, &pki.serverCert, nil)
	return transportTestCollectors{
		plain:     plain,
		plainAddr: plainAddr,
		secure:    secure,
		tlsAddr:   tlsAddr,
	}
}

func TestOTLPTransport_schemeAuthoritativeTLS(t *testing.T) {
	pki := newTestPKI(t)
	cols := startTransportCollectors(t, pki)

	runTransportSchemeCases(t, cols, []transportSchemeCase{
		{
			name:     "https uses TLS with CA",
			endpoint: "https://" + cols.tlsAddr + "/v1/traces",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile},
			wantTLS:  true,
		},
		{
			name:     "https ignores generic insecure",
			endpoint: "https://" + cols.tlsAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
				"OTEL_EXPORTER_OTLP_INSECURE":    "true",
			},
			wantTLS: true,
		},
		{
			name:     "https ignores traces insecure",
			endpoint: "https://" + cols.tlsAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":     pki.caFile,
				"OTEL_EXPORTER_OTLP_TRACES_INSECURE": "true",
			},
			wantTLS: true,
		},
	})
}

func TestOTLPTransport_schemeAuthoritativeCleartext(t *testing.T) {
	pki := newTestPKI(t)
	cols := startTransportCollectors(t, pki)

	runTransportSchemeCases(t, cols, []transportSchemeCase{
		{
			name:     "http stays cleartext with valid CA and generic insecure false",
			endpoint: "http://" + cols.plainAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
				"OTEL_EXPORTER_OTLP_INSECURE":    "false",
			},
		},
		{
			name:     "http stays cleartext with valid CA and traces insecure false",
			endpoint: "http://" + cols.plainAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":     pki.caFile,
				"OTEL_EXPORTER_OTLP_TRACES_INSECURE": "false",
			},
		},
		{
			name:     "schemeless stays cleartext with valid CA and insecure false",
			endpoint: cols.plainAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
				"OTEL_EXPORTER_OTLP_INSECURE":    "false",
			},
		},
		{
			name:     "http stays cleartext with valid client certificate pair",
			endpoint: "http://" + cols.plainAddr,
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
		},
		{
			name:           "manual config stays cleartext despite CA environment",
			manualEndpoint: cols.plainAddr,
			env:            map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile},
		},
	})
}

func runTransportSchemeCases(t *testing.T, cols transportTestCollectors, cases []transportSchemeCase) {
	t.Helper()
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runTransportSchemeCase(t, cols, tc)
		})
	}
}

func runTransportSchemeCase(t *testing.T, cols transportTestCollectors, tc transportSchemeCase) {
	t.Helper()
	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_TIMEOUT", "1000")
	for key, value := range tc.env {
		t.Setenv(key, value)
	}

	before := snapshotTransportCounts(cols)
	cfg := transportSchemeConfig(t, tc)
	if err := exportOneSpan(t, cfg); err != nil {
		t.Fatalf("export span: %v", err)
	}
	deltas := snapshotTransportCounts(cols).sub(before)
	assertTransportCounts(t, deltas, tc.wantTLS)
}

func transportSchemeConfig(t *testing.T, tc transportSchemeCase) telemetry.Config {
	t.Helper()
	if tc.manualEndpoint != "" {
		return telemetry.Config{
			ServiceName:  "proxy",
			OTLPEndpoint: tc.manualEndpoint,
			SampleRatio:  1,
		}
	}
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", tc.endpoint)
	cfg, err := telemetry.ConfigFromEnv("proxy", "test")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if cfg.OTLPTLS != tc.wantTLS {
		t.Fatalf("OTLPTLS = %v, want %v", cfg.OTLPTLS, tc.wantTLS)
	}
	cfg.SampleRatio = 1
	return cfg
}

func snapshotTransportCounts(cols transportTestCollectors) transportCounts {
	return transportCounts{
		plain:  cols.plain.count(),
		secure: cols.secure.count(),
	}
}

func (c transportCounts) sub(other transportCounts) transportCounts {
	return transportCounts{
		plain:  c.plain - other.plain,
		secure: c.secure - other.secure,
	}
}

func assertTransportCounts(t *testing.T, deltas transportCounts, wantTLS bool) {
	t.Helper()
	if wantTLS {
		assertTLSRouteCounts(t, deltas)
		return
	}
	assertCleartextRouteCounts(t, deltas)
}

func assertTLSRouteCounts(t *testing.T, deltas transportCounts) {
	t.Helper()
	if deltas.secure < 1 || deltas.plain != 0 {
		t.Fatalf("TLS export counts: secure=%d plain=%d", deltas.secure, deltas.plain)
	}
}

func assertCleartextRouteCounts(t *testing.T, deltas transportCounts) {
	t.Helper()
	if deltas.plain < 1 || deltas.secure != 0 {
		t.Fatalf("cleartext export counts: plain=%d secure=%d", deltas.plain, deltas.secure)
	}
}

func TestOTLPTransport_httpsNeverDowngradesToCleartext(t *testing.T) {
	pki := newTestPKI(t)
	plain, plainAddr := startTestCollector(t, nil, nil)

	cases := []struct {
		name string
		env  map[string]string
	}{
		{name: "no CA"},
		{
			name: "with CA and generic insecure true",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
				"OTEL_EXPORTER_OTLP_INSECURE":    "true",
			},
		},
		{
			name: "with CA and traces insecure true",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":     pki.caFile,
				"OTEL_EXPORTER_OTLP_TRACES_INSECURE": "true",
			},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			clearOTLPEnv(t)
			t.Setenv("OTEL_SERVICE_NAME", "proxy")
			t.Setenv("OTEL_EXPORTER_OTLP_TRACES_TIMEOUT", "300")
			t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "https://"+plainAddr)
			for key, value := range tc.env {
				t.Setenv(key, value)
			}

			cfg, err := telemetry.ConfigFromEnv("proxy", "test")
			if err != nil {
				t.Fatalf("ConfigFromEnv: %v", err)
			}
			if !cfg.OTLPTLS {
				t.Fatal("https endpoint must set OTLPTLS")
			}
			cfg.SampleRatio = 1

			before := plain.count()
			if err := exportOneSpan(t, cfg); err == nil {
				t.Fatal("https export to a plaintext collector succeeded; TLS was downgraded")
			}
			if delta := plain.count() - before; delta != 0 {
				t.Fatalf("plaintext collector received %d export(s) for an https endpoint", delta)
			}
		})
	}
}

func TestOTLPTransport_mTLSClientCertificate(t *testing.T) {
	pki := newTestPKI(t)
	caPool := x509.NewCertPool()
	if !caPool.AppendCertsFromPEM(pki.caPEM) {
		t.Fatal("append test CA")
	}
	secure, addr := startTestCollector(t, &pki.serverCert, caPool)

	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_TRACES_TIMEOUT", "1000")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "https://"+addr)
	t.Setenv("OTEL_EXPORTER_OTLP_CERTIFICATE", pki.caFile)
	t.Setenv("OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE", pki.clientCertFile)
	t.Setenv("OTEL_EXPORTER_OTLP_CLIENT_KEY", pki.clientKeyFile)

	cfg, err := telemetry.ConfigFromEnv("proxy", "test")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	cfg.SampleRatio = 1
	before := secure.count()
	if err := exportOneSpan(t, cfg); err != nil {
		t.Fatalf("mTLS export: %v", err)
	}
	if secure.count() <= before {
		t.Fatal("mTLS collector did not receive span")
	}
}

func TestOTLPTransport_rejectsUntrustedCA(t *testing.T) {
	serverPKI := newTestPKI(t)
	otherPKI := newTestPKI(t)
	secure, addr := startTestCollector(t, &serverPKI.serverCert, nil)
	endpoint := httpsLoopbackEndpoint(t, addr)

	cases := []struct {
		name string
		env  map[string]string
	}{
		{
			name: "wrong CA file",
			env:  map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": otherPKI.caFile},
		},
		{
			name: "default system roots",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfg := traceExporterConfigFromEnv(t, endpoint, "300", tc.env)
			assertExportFailsWithNoSpans(t, secure, cfg)
		})
	}
}

func TestOTLPTransport_rejectsTLS11OnlyCollector(t *testing.T) {
	pki := newTestPKI(t)
	legacy, addr := startTestCollectorWithTLS(t, &tls.Config{
		Certificates: []tls.Certificate{pki.serverCert},
		MinVersion:   tls.VersionTLS11,
		MaxVersion:   tls.VersionTLS11,
	})
	cfg := traceExporterConfigFromEnv(t, httpsLoopbackEndpoint(t, addr), "300", map[string]string{
		"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
	})
	assertExportFailsWithNoSpans(t, legacy, cfg)
}

func TestOTLPTransport_rejectsHostnameMismatch(t *testing.T) {
	pki := newTestPKI(t)
	mismatchedCert := pki.serverCertWithSANs(t, 4, []string{"wrong.example"}, nil)
	secure, addr := startTestCollector(t, &mismatchedCert, nil)

	cfg := traceExporterConfigFromEnv(t, httpsLoopbackEndpoint(t, addr), "300", map[string]string{
		"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile,
	})
	assertExportFailsWithNoSpans(t, secure, cfg)
}

func TestOTLPTransport_rejectsMissingOrUntrustedClientCertificate(t *testing.T) {
	pki := newTestPKI(t)
	otherPKI := newTestPKI(t)
	caPool := x509.NewCertPool()
	if !caPool.AppendCertsFromPEM(pki.caPEM) {
		t.Fatal("append test CA")
	}
	secure, addr := startTestCollector(t, &pki.serverCert, caPool)
	endpoint := httpsLoopbackEndpoint(t, addr)

	cases := []struct {
		name string
		env  map[string]string
	}{
		{
			name: "no client certificate",
			env:  map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile},
		},
		{
			name: "client certificate signed by untrusted CA",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":        pki.caFile,
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": otherPKI.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         otherPKI.clientKeyFile,
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfg := traceExporterConfigFromEnv(t, endpoint, "300", tc.env)
			assertExportFailsWithNoSpans(t, secure, cfg)
		})
	}
}

func TestOTLPTransport_traceSpecificTLSVariablesOverrideGeneric(t *testing.T) {
	pki := newTestPKI(t)
	otherPKI := newTestPKI(t)

	t.Run("traces CA overrides untrusted generic CA", func(t *testing.T) {
		secure, addr := startTestCollector(t, &pki.serverCert, nil)
		cfg := traceExporterConfigFromEnv(t, httpsLoopbackEndpoint(t, addr), "1000", map[string]string{
			"OTEL_EXPORTER_OTLP_CERTIFICATE":        otherPKI.caFile,
			"OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE": pki.caFile,
		})
		before := secure.count()
		if err := exportOneSpan(t, cfg); err != nil {
			t.Fatalf("export with traces CA override: %v", err)
		}
		if secure.count() <= before {
			t.Fatal("TLS collector did not receive span")
		}
	})

	t.Run("traces client pair overrides untrusted generic pair", func(t *testing.T) {
		caPool := x509.NewCertPool()
		if !caPool.AppendCertsFromPEM(pki.caPEM) {
			t.Fatal("append test CA")
		}
		secure, addr := startTestCollector(t, &pki.serverCert, caPool)
		cfg := traceExporterConfigFromEnv(t, httpsLoopbackEndpoint(t, addr), "1000", map[string]string{
			"OTEL_EXPORTER_OTLP_CERTIFICATE":               pki.caFile,
			"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE":        otherPKI.clientCertFile,
			"OTEL_EXPORTER_OTLP_CLIENT_KEY":                otherPKI.clientKeyFile,
			"OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE": pki.clientCertFile,
			"OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY":         pki.clientKeyFile,
		})
		before := secure.count()
		if err := exportOneSpan(t, cfg); err != nil {
			t.Fatalf("export with traces client pair override: %v", err)
		}
		if secure.count() <= before {
			t.Fatal("mTLS collector did not receive span")
		}
	})
}
