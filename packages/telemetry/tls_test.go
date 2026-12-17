package telemetry_test

import (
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

	serverCertPEM, serverKeyPEM := newLeafCert(t, caCert, caKey, 2, "ibex-test-server", x509.ExtKeyUsageServerAuth)
	serverCert, err := tls.X509KeyPair(serverCertPEM, serverKeyPEM)
	if err != nil {
		t.Fatalf("server key pair: %v", err)
	}
	clientCertPEM, clientKeyPEM := newLeafCert(t, caCert, caKey, 3, "ibex-test-client", x509.ExtKeyUsageClientAuth)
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

func newLeafCert(t *testing.T, caCert *x509.Certificate, caKey *ecdsa.PrivateKey, serial int64, cn string, usage x509.ExtKeyUsage) ([]byte, []byte) {
	t.Helper()
	return newLeafCertWithSANs(t, caCert, caKey, serial, cn, usage,
		[]string{"localhost"}, []net.IP{net.ParseIP("127.0.0.1"), net.ParseIP("::1")})
}

func newLeafCertWithSANs(t *testing.T, caCert *x509.Certificate, caKey *ecdsa.PrivateKey, serial int64, cn string, usage x509.ExtKeyUsage, dnsNames []string, ipAddresses []net.IP) ([]byte, []byte) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate leaf key: %v", err)
	}
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(serial),
		Subject:      pkix.Name{CommonName: cn},
		NotBefore:    time.Now().Add(-time.Hour),
		NotAfter:     time.Now().Add(time.Hour),
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{usage},
		DNSNames:     dnsNames,
		IPAddresses:  ipAddresses,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, caCert, &key.PublicKey, caKey)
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
	certPEM, keyPEM := newLeafCertWithSANs(t, p.caCert, p.caKey, serial, "ibex-test-server", x509.ExtKeyUsageServerAuth, dnsNames, ipAddresses)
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

func TestConfigFromEnv_certificateFailClosed(t *testing.T) {
	pki := newTestPKI(t)
	dir := t.TempDir()
	missing := filepath.Join(dir, "missing.pem")
	emptyFile := writeTestFile(t, dir, "empty.pem", []byte(" \n"))
	malformedFile := writeTestFile(t, dir, "malformed.pem", []byte("not a certificate"))

	cases := []struct {
		name     string
		endpoint string
		env      map[string]string
		wantErr  bool
	}{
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
		{
			name:     "invalid client cert rejected even for http endpoint",
			endpoint: "http://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": malformedFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
			wantErr: true,
		},
		{
			name:     "client cert without key",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile},
			wantErr:  true,
		},
		{
			name:     "client key without cert",
			endpoint: "https://collector.example:4317",
			env:      map[string]string{"OTEL_EXPORTER_OTLP_CLIENT_KEY": pki.clientKeyFile},
			wantErr:  true,
		},
		{
			name:     "missing client cert file",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": missing,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
			wantErr: true,
		},
		{
			name:     "missing client key file",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         missing,
			},
			wantErr: true,
		},
		{
			name:     "empty client cert file",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": emptyFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
			wantErr: true,
		},
		{
			name:     "malformed client cert file",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": malformedFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.clientKeyFile,
			},
			wantErr: true,
		},
		{
			name:     "malformed client key file",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         malformedFile,
			},
			wantErr: true,
		},
		{
			name:     "mismatched client key",
			endpoint: "https://collector.example:4317",
			env: map[string]string{
				"OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE": pki.clientCertFile,
				"OTEL_EXPORTER_OTLP_CLIENT_KEY":         pki.otherKeyFile,
			},
			wantErr: true,
		},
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
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			clearOTLPEnv(t)
			t.Setenv("OTEL_SERVICE_NAME", "proxy")
			t.Setenv("OTEL_EXPORTER_OTLP_ENDPOINT", tc.endpoint)
			for key, value := range tc.env {
				t.Setenv(key, value)
			}

			cfg, err := telemetry.ConfigFromEnv("proxy", "development")
			if tc.wantErr {
				if err == nil {
					t.Fatalf("ConfigFromEnv succeeded, want error (cfg=%+v)", cfg)
				}
				return
			}
			if err != nil {
				t.Fatalf("ConfigFromEnv: %v", err)
			}
			if cfg.ServiceName != "proxy" {
				t.Fatalf("service name: %q", cfg.ServiceName)
			}
		})
	}
}
