package totpenroll

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"google.golang.org/grpc/credentials/insecure"
)

func TestDefaultDial(t *testing.T) {
	t.Parallel()
	conn, err := defaultDial("127.0.0.1:1", insecure.NewCredentials())
	requireNoError(t, "default dial", err)
	if conn != nil {
		_ = conn.Close()
	}
	if _, err := defaultDial("passthrough:///%zz", insecure.NewCredentials()); err == nil {
		t.Fatal("default dial: expected error for malformed target")
	}
}

func TestFlagIdentifierValidate(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name    string
		value   string
		wantErr string
	}{
		{"empty", "", "is required"},
		{"max length", strings.Repeat("a", maxIdentifierBytes), ""},
		{"too long", strings.Repeat("a", maxIdentifierBytes+1), "at most 128 bytes"},
		{"space", "a b", "must not contain whitespace"},
		{"tab", "a\tb", "must not contain whitespace"},
		{"newline", "a\nb", "must not contain whitespace"},
		{"valid", "org-1", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			err := (flagIdentifier{name: "-org-id", value: tc.value}).validate()
			if tc.wantErr == "" {
				requireNoError(t, tc.name, err)
				return
			}
			requireError(t, tc.name, err)
			requireContains(t, tc.name, err.Error(), tc.wantErr)
		})
	}
}

func writeTestTLSPair(t *testing.T) (certPath, keyPath string) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	requireNoError(t, "generate key", err)
	tmpl := &x509.Certificate{
		SerialNumber:          big.NewInt(1),
		Subject:               pkix.Name{CommonName: "ibex totpenroll test"},
		NotBefore:             time.Now().Add(-time.Hour),
		NotAfter:              time.Now().Add(time.Hour),
		KeyUsage:              x509.KeyUsageCertSign | x509.KeyUsageDigitalSignature,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth},
		BasicConstraintsValid: true,
		IsCA:                  true,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	requireNoError(t, "create cert", err)
	keyDER, err := x509.MarshalECPrivateKey(key)
	requireNoError(t, "marshal key", err)
	dir := t.TempDir()
	certPath = filepath.Join(dir, "cert.pem")
	keyPath = filepath.Join(dir, "key.pem")
	certPEM := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	keyPEM := pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER})
	requireNoError(t, "write cert", os.WriteFile(certPath, certPEM, 0o644))
	requireNoError(t, "write key", os.WriteFile(keyPath, keyPEM, 0o600))
	return certPath, keyPath
}

func TestTransportCredentials(t *testing.T) {
	t.Parallel()
	certPath, keyPath := writeTestTLSPair(t)
	caNoPEM := writeTempFile(t, "ca-nopem.pem", "not a cert", 0o644)
	badKey := writeTempFile(t, "bad-key.pem", "not a key", 0o600)
	cases := []struct {
		name    string
		flags   commonFlags
		wantErr string
	}{
		{
			name:  "insecure",
			flags: commonFlags{insecure: true},
		},
		{
			name:    "missing ca",
			flags:   commonFlags{caFile: filepath.Join(t.TempDir(), "absent.pem")},
			wantErr: "read CA file",
		},
		{
			name:    "ca without pem",
			flags:   commonFlags{caFile: caNoPEM},
			wantErr: "contains no PEM certificates",
		},
		{
			name:  "ca only",
			flags: commonFlags{caFile: certPath},
		},
		{
			name:  "mutual tls",
			flags: commonFlags{caFile: certPath, certFile: certPath, keyFile: keyPath},
		},
		{
			name:    "invalid client key",
			flags:   commonFlags{caFile: certPath, certFile: certPath, keyFile: badKey},
			wantErr: "load client certificate",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			creds, err := transportCredentials(tc.flags)
			if tc.wantErr == "" {
				requireNoError(t, tc.name, err)
				if creds == nil {
					t.Fatal(tc.name + ": nil credentials")
				}
				return
			}
			requireError(t, tc.name, err)
			requireContains(t, tc.name, err.Error(), tc.wantErr)
		})
	}
}
