package telemetry

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestClientTLSConfig_defaultConfig(t *testing.T) {
	tlsCfg, err := clientTLSConfig(Config{})
	if err != nil {
		t.Fatalf("clientTLSConfig(Config{}): %v", err)
	}
	assertTLSMinVersion12(t, tlsCfg)
	if tlsCfg.RootCAs != nil {
		t.Fatal("default RootCAs is non-nil, want nil")
	}
	if len(tlsCfg.Certificates) != 0 {
		t.Fatalf("default Certificates has %d entries, want 0", len(tlsCfg.Certificates))
	}
}

func TestClientTLSConfig_customCAFile(t *testing.T) {
	caFile := writeEphemeralCAFile(t)
	cfg := Config{tlsEnv: otlpTLSEnv{
		ca: envValue{name: "OTEL_EXPORTER_OTLP_CERTIFICATE", value: caFile},
	}}
	tlsCfg, err := clientTLSConfig(cfg)
	if err != nil {
		t.Fatalf("clientTLSConfig with CA file: %v", err)
	}
	assertTLSMinVersion12(t, tlsCfg)
	if tlsCfg.RootCAs == nil {
		t.Fatal("RootCAs is nil, want loaded CA pool")
	}
}

func assertTLSMinVersion12(t *testing.T, tlsCfg *tls.Config) {
	t.Helper()
	if tlsCfg == nil {
		t.Fatal("tls config is nil")
	}
	if tlsCfg.MinVersion < tls.VersionTLS12 {
		t.Fatalf("MinVersion = %d, want >= TLS 1.2 (%d)", tlsCfg.MinVersion, tls.VersionTLS12)
	}
}

func writeEphemeralCAFile(t *testing.T) string {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatalf("generate CA key: %v", err)
	}
	tmpl := &x509.Certificate{
		SerialNumber:          big.NewInt(1),
		Subject:               pkix.Name{CommonName: "ibex-internal-test-ca"},
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().Add(time.Hour),
		KeyUsage:              x509.KeyUsageCertSign | x509.KeyUsageCRLSign,
		BasicConstraintsValid: true,
		IsCA:                  true,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatalf("create CA certificate: %v", err)
	}
	caPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	path := filepath.Join(t.TempDir(), "ca.pem")
	if err := os.WriteFile(path, caPEM, 0o600); err != nil {
		t.Fatalf("write CA file: %v", err)
	}
	return path
}
