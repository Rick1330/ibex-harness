package telemetry_test

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/telemetry"
)

type testPKI struct {
	caPEM          []byte
	caFile         string
	caCert         *x509.Certificate
	caKey          *ecdsa.PrivateKey
	clientCertFile string
	clientKeyFile  string
	otherKeyFile   string
	serverCert     tls.Certificate
}

func newTestPKI(t *testing.T) testPKI {
	t.Helper()
	caKey, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate CA key: %v", err)
	}
	caTmpl := &x509.Certificate{
		SerialNumber:          big.NewInt(1),
		Subject:               pkix.Name{CommonName: "ibex-test-ca"},
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().Add(time.Hour),
		KeyUsage:              x509.KeyUsageCertSign | x509.KeyUsageCRLSign,
		BasicConstraintsValid: true,
		IsCA:                  true,
	}
	caDER, err := x509.CreateCertificate(rand.Reader, caTmpl, caTmpl, &caKey.PublicKey, caKey)
	if err != nil {
		t.Fatalf("create CA certificate: %v", err)
	}
	caCert, err := x509.ParseCertificate(caDER)
	if err != nil {
		t.Fatalf("parse CA certificate: %v", err)
	}
	caPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: caDER})

	serverCertPEM, serverKeyPEM := newLeafCert(t, leafCertOptions{
		caCert: caCert,
		caKey:  caKey,
		serial: 2,
		cn:     "ibex-test-server",
		usage:  x509.ExtKeyUsageServerAuth,
	}.withDefaultSANs())
	serverCert, err := tls.X509KeyPair(serverCertPEM, serverKeyPEM)
	if err != nil {
		t.Fatalf("server key pair: %v", err)
	}
	clientCertPEM, clientKeyPEM := newLeafCert(t, leafCertOptions{
		caCert: caCert,
		caKey:  caKey,
		serial: 3,
		cn:     "ibex-test-client",
		usage:  x509.ExtKeyUsageClientAuth,
	}.withDefaultSANs())
	otherKeyPEM := newPrivateKeyPEM(t)

	dir := t.TempDir()
	return testPKI{
		caPEM:          caPEM,
		caFile:         writeTestFile(t, dir, "ca.pem", caPEM),
		caCert:         caCert,
		caKey:          caKey,
		clientCertFile: writeTestFile(t, dir, "client.pem", clientCertPEM),
		clientKeyFile:  writeTestFile(t, dir, "client.key", clientKeyPEM),
		otherKeyFile:   writeTestFile(t, dir, "other.key", otherKeyPEM),
		serverCert:     serverCert,
	}
}

type leafCertOptions struct {
	caCert   *x509.Certificate
	caKey    *ecdsa.PrivateKey
	serial   int64
	cn       string
	usage    x509.ExtKeyUsage
	dnsNames []string
	ips      []net.IP
}

func (o leafCertOptions) withDefaultSANs() leafCertOptions {
	o.dnsNames = []string{"localhost"}
	o.ips = []net.IP{net.ParseIP("127.0.0.1"), net.ParseIP("::1")}
	return o
}

func newLeafCert(t *testing.T, opts leafCertOptions) ([]byte, []byte) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate leaf key: %v", err)
	}
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(opts.serial),
		Subject:      pkix.Name{CommonName: opts.cn},
		NotBefore:    time.Now().Add(-time.Hour),
		NotAfter:     time.Now().Add(time.Hour),
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{opts.usage},
		DNSNames:     opts.dnsNames,
		IPAddresses:  opts.ips,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, opts.caCert, &key.PublicKey, opts.caKey)
	if err != nil {
		t.Fatalf("create leaf certificate: %v", err)
	}
	keyDER, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatalf("marshal leaf key: %v", err)
	}
	certPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: keyDER})
	return certPEM, keyPEM
}

func (p testPKI) serverCertWithSANs(t *testing.T, serial int64, dnsNames []string, ipAddresses []net.IP) tls.Certificate {
	t.Helper()
	certPEM, keyPEM := newLeafCert(t, leafCertOptions{
		caCert:   p.caCert,
		caKey:    p.caKey,
		serial:   serial,
		cn:       "ibex-test-server",
		usage:    x509.ExtKeyUsageServerAuth,
		dnsNames: dnsNames,
		ips:      ipAddresses,
	})
	cert, err := tls.X509KeyPair(certPEM, keyPEM)
	if err != nil {
		t.Fatalf("server key pair: %v", err)
	}
	return cert
}

func newPrivateKeyPEM(t *testing.T) []byte {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate key: %v", err)
	}
	keyDER, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatalf("marshal key: %v", err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: keyDER})
}

func writeTestFile(t *testing.T, dir, name string, data []byte) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatalf("write %s: %v", name, err)
	}
	return path
}

type certificateFailClosedCase struct {
	name     string
	endpoint string
	env      map[string]string
	wantErr  bool
}

func runCertificateFailClosedCases(t *testing.T, cases []certificateFailClosedCase) {
	t.Helper()
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runCertificateFailClosedCase(t, tc)
		})
	}
}

func runCertificateFailClosedCase(t *testing.T, tc certificateFailClosedCase) {
	t.Helper()
	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", tc.endpoint)
	for key, value := range tc.env {
		t.Setenv(key, value)
	}

	cfg, err := telemetry.ConfigFromEnv("proxy", "development")
	if tc.wantErr {
		assertCertificateConfigError(t, cfg, err)
		return
	}
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	if cfg.ServiceName != "proxy" {
		t.Fatalf("service name: %q", cfg.ServiceName)
	}
}

func assertCertificateConfigError(t *testing.T, cfg telemetry.Config, err error) {
	t.Helper()
	if err == nil {
		t.Fatalf("ConfigFromEnv succeeded, want error (cfg=%+v)", cfg)
	}
	if cfg != (telemetry.Config{}) {
		t.Fatalf("ConfigFromEnv returned non-zero config on error: %+v", cfg)
	}
}

func TestConfigFromEnv_certificateInputsFailClosed(t *testing.T) {
	dir := t.TempDir()
	missing := filepath.Join(dir, "missing.pem")
	emptyFile := writeTestFile(t, dir, "empty.pem", []byte(" \n"))
	malformedFile := writeTestFile(t, dir, "malformed.pem", []byte("not a certificate"))

	runCertificateFailClosedCases(t, []certificateFailClosedCase{
		{
			name:     "missing CA file",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": missing},
			wantErr:  true,
		},
		{
			name:     "unreadable CA directory",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": dir},
			wantErr:  true,
		},
		{
			name:     "empty CA file",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": emptyFile},
			wantErr:  true,
		},
		{
			name:     "malformed CA file",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": malformedFile},
			wantErr:  true,
		},
		{
			name:     "invalid CA rejected even for http endpoint",
			endpoint: "http://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": missing},
			wantErr:  true,
		},
		{
			name:     "invalid CA rejected even with empty endpoint",
			endpoint: "",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": malformedFile},
			wantErr:  true,
		},
	})
}

func clientCertEnv(certFile, keyFile string) map[string]string {
	env := map[string]string{}
	if certFile != "" {
		env["OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE"] = certFile
	}
	if keyFile != "" {
		env["OTEL_EXPORTER_OTLP_CLIENT_KEY"] = keyFile
	}
	return env
}

func TestConfigFromEnv_clientCertInputsFailClosed(t *testing.T) {
	pki := newTestPKI(t)
	dir := t.TempDir()
	missing := filepath.Join(dir, "missing.pem")
	emptyFile := writeTestFile(t, dir, "empty.pem", []byte(" \n"))
	malformedFile := writeTestFile(t, dir, "malformed.pem", []byte("not a certificate"))
	httpsEndpoint := "https://collector.example:4317"
	httpEndpoint := "http://collector.example:4317"

	runCertificateFailClosedCases(t, []certificateFailClosedCase{
		{"invalid client cert rejected even for http endpoint", httpEndpoint, clientCertEnv(malformedFile, pki.clientKeyFile), true},
		{"client cert without key", httpsEndpoint, clientCertEnv(pki.clientCertFile, ""), true},
		{"client key without cert", httpsEndpoint, clientCertEnv("", pki.clientKeyFile), true},
		{"missing client cert file", httpsEndpoint, clientCertEnv(missing, pki.clientKeyFile), true},
		{"missing client key file", httpsEndpoint, clientCertEnv(pki.clientCertFile, missing), true},
		{"empty client cert file", httpsEndpoint, clientCertEnv(emptyFile, pki.clientKeyFile), true},
		{"malformed client cert file", httpsEndpoint, clientCertEnv(malformedFile, pki.clientKeyFile), true},
		{"malformed client key file", httpsEndpoint, clientCertEnv(pki.clientCertFile, malformedFile), true},
		{"mismatched client key", httpsEndpoint, clientCertEnv(pki.clientCertFile, pki.otherKeyFile), true},
		{"empty endpoint client cert without key", "", clientCertEnv(pki.clientCertFile, ""), true},
		{"empty endpoint client key without cert", "", clientCertEnv("", pki.clientKeyFile), true},
		{"empty endpoint missing client cert file", "", clientCertEnv(missing, pki.clientKeyFile), true},
		{"empty endpoint missing client key file", "", clientCertEnv(pki.clientCertFile, missing), true},
		{"empty endpoint malformed client cert file", "", clientCertEnv(malformedFile, pki.clientKeyFile), true},
		{"empty endpoint malformed client key file", "", clientCertEnv(pki.clientCertFile, malformedFile), true},
		{"empty endpoint mismatched client key", "", clientCertEnv(pki.clientCertFile, pki.otherKeyFile), true},
		{"http endpoint client key without cert", httpEndpoint, clientCertEnv("", pki.clientKeyFile), true},
		{"http endpoint mismatched client key", httpEndpoint, clientCertEnv(pki.clientCertFile, pki.otherKeyFile), true},
	})
}

func TestConfigFromEnv_certificateValidSettings(t *testing.T) {
	pki := newTestPKI(t)
	runCertificateFailClosedCases(t, []certificateFailClosedCase{
		{
			name:     "valid CA",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CERTIFICATE": pki.caFile},
		},
		{
			name:     "valid client pair and CA",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":        pki.caFile,
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
		},
		{
			name:     "valid client pair on http endpoint still validated and succeeds",
			endpoint: "http://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
		},
	})
}

func TestConfigFromEnv_tracesCertificateOverrides(t *testing.T) {
	pki := newTestPKI(t)
	dir := t.TempDir()
	missing := filepath.Join(dir, "missing.pem")

	runCertificateFailClosedCases(t, []certificateFailClosedCase{
		{
			name:     "traces CA invalid overrides generic valid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":        pki.caFile,
				"OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE": missing,
			},
			wantErr: true,
		},
		{
			name:     "traces CA valid overrides generic invalid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CERTIFICATE":        missing,
				"OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE": pki.caFile,
			},
		},
		{
			name:     "traces client cert invalid overrides generic valid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE":        pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":                pki.clientKeyFile,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE": missing,
			},
			wantErr: true,
		},
		{
			name:     "traces client key invalid overrides generic valid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE":        pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":                pki.clientKeyFile,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY":         missing,
			},
			wantErr: true,
		},
		{
			name:     "traces client pair valid overrides generic invalid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE":        missing,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":                missing,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY":         pki.clientKeyFile,
			},
		},
		{
			name:     "traces key valid overrides generic key invalid",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         missing,
				"OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY":  pki.clientKeyFile,
			},
		},
	})
}

type initRevalidationCase struct {
	name    string
	envKind string
	file    string
	corrupt bool
}

func TestInit_revalidatesCertificateFilesAfterConfigFromEnv(t *testing.T) {
	cases := []initRevalidationCase{
		{name: "deleted CA file", envKind: "ca", file: "ca"},
		{name: "corrupted CA file", envKind: "ca", file: "ca", corrupt: true},
		{name: "deleted client cert file", envKind: "client", file: "clientCert"},
		{name: "corrupted client cert file", envKind: "client", file: "clientCert", corrupt: true},
		{name: "deleted client key file", envKind: "client", file: "clientKey"},
		{name: "corrupted client key file", envKind: "client", file: "clientKey", corrupt: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runInitRevalidationCase(t, tc)
		})
	}
}

func runInitRevalidationCase(t *testing.T, tc initRevalidationCase) {
	t.Helper()
	pki := newTestPKI(t)
	target := selectRevalidationFile(pki, tc.file)
	setRevalidationEnv(t, pki, tc.envKind)
	cfg, err := telemetry.ConfigFromEnv("proxy", "development")
	if err != nil {
		t.Fatalf("ConfigFromEnv: %v", err)
	}
	mutateCertificateFile(t, target, tc.corrupt)
	if _, err := telemetry.Init(context.Background(), cfg); err == nil {
		t.Fatal("Init succeeded after certificate file mutation, want error")
	}
}

func setRevalidationEnv(t *testing.T, pki testPKI, envKind string) {
	t.Helper()
	clearOTLPEnv(t)
	t.Setenv("OTEL_SERVICE_NAME", "proxy")
	t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "https://collector.example:4317")
	if envKind == "ca" {
		t.Setenv("OTEL_EXPORTER_OTLP_CERTIFICATE", pki.caFile)
		return
	}
	t.Setenv("OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE", pki.clientCertFile)
	t.Setenv("OTEL_EXPORTER_OTLP_CLIENT_KEY", pki.clientKeyFile)
}

func selectRevalidationFile(pki testPKI, fileKind string) string {
	switch fileKind {
	case "ca":
		return pki.caFile
	case "clientCert":
		return pki.clientCertFile
	default:
		return pki.clientKeyFile
	}
}

func mutateCertificateFile(t *testing.T, path string, corrupt bool) {
	t.Helper()
	if corrupt {
		if err := os.WriteFile(path, []byte("corrupted certificate"), 0o600); err != nil {
			t.Fatalf("corrupt certificate file: %v", err)
		}
		return
	}
	if err := os.Remove(path); err != nil {
		t.Fatalf("remove certificate file: %v", err)
	}
}
