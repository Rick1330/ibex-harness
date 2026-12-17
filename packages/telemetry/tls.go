package telemetry

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"os"
	"strings"
)

const (
	caCertEnv           = "OTEL_EXPORTER_OTLP_CERTIFICATE"
	tracesCACertEnv     = "OTEL_EXPORTER_OTLP_TRACES_CERTIFICATE"
	clientCertEnv       = "OTEL_EXPORTER_OTLP_CLIENT_CERTIFICATE"
	tracesClientCertEnv = "OTEL_EXPORTER_OTLP_TRACES_CLIENT_CERTIFICATE"
	clientKeyEnv        = "OTEL_EXPORTER_OTLP_CLIENT_KEY"
	tracesClientKeyEnv  = "OTEL_EXPORTER_OTLP_TRACES_CLIENT_KEY"
)

type envValue struct {
	name  string
	value string
}

type otlpTLSEnv struct {
	ca         envValue
	clientCert envValue
	clientKey  envValue
}

func resolveTLSEnv() (otlpTLSEnv, error) {
	resolved := otlpTLSEnv{
		ca:         resolveEnvValue(tracesCACertEnv, caCertEnv),
		clientCert: resolveEnvValue(tracesClientCertEnv, clientCertEnv),
		clientKey:  resolveEnvValue(tracesClientKeyEnv, clientKeyEnv),
	}
	if _, err := resolved.tlsConfig(); err != nil {
		return otlpTLSEnv{}, err
	}
	return resolved, nil
}

func (e otlpTLSEnv) empty() bool {
	return e.ca.value == "" && e.clientCert.value == "" && e.clientKey.value == ""
}

func (e otlpTLSEnv) tlsConfig() (*tls.Config, error) {
	if e.empty() {
		return nil, nil
	}
	tlsCfg := &tls.Config{MinVersion: tls.VersionTLS12}
	if err := e.applyCACert(tlsCfg); err != nil {
		return nil, err
	}
	if err := e.applyClientCertPair(tlsCfg); err != nil {
		return nil, err
	}
	return tlsCfg, nil
}

func (e otlpTLSEnv) applyCACert(tlsCfg *tls.Config) error {
	if e.ca.value == "" {
		return nil
	}
	pool, err := loadCertPool(e.ca)
	if err != nil {
		return err
	}
	tlsCfg.RootCAs = pool
	return nil
}

func (e otlpTLSEnv) applyClientCertPair(tlsCfg *tls.Config) error {
	if !e.hasClientCredentials() {
		return nil
	}
	return loadClientCertPair(tlsCfg, e.clientCert, e.clientKey)
}

func (e otlpTLSEnv) hasClientCredentials() bool {
	return e.clientCert.value != "" || e.clientKey.value != ""
}

func resolveEnvValue(primary, fallback string) envValue {
	if v := strings.TrimSpace(os.Getenv(primary)); v != "" {
		return envValue{name: primary, value: v}
	}
	if v := strings.TrimSpace(os.Getenv(fallback)); v != "" {
		return envValue{name: fallback, value: v}
	}
	return envValue{}
}

func loadCertPool(v envValue) (*x509.CertPool, error) {
	pemBytes, err := readPEMFile(v)
	if err != nil {
		return nil, err
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(pemBytes) {
		return nil, fmt.Errorf("%s: %q contains no valid PEM certificate", v.name, v.value)
	}
	return pool, nil
}

func loadClientCertPair(tlsCfg *tls.Config, cert, key envValue) error {
	if cert.value == "" {
		return fmt.Errorf("%s is set but no client certificate is configured (%s or %s)", key.name, tracesClientCertEnv, clientCertEnv)
	}
	if key.value == "" {
		return fmt.Errorf("%s is set but no client key is configured (%s or %s)", cert.name, tracesClientKeyEnv, clientKeyEnv)
	}
	certPEM, err := readPEMFile(cert)
	if err != nil {
		return err
	}
	keyPEM, err := readPEMFile(key)
	if err != nil {
		return err
	}
	pair, err := tls.X509KeyPair(certPEM, keyPEM)
	if err != nil {
		return fmt.Errorf("%s/%s: invalid client certificate and key pair: %w", cert.name, key.name, err)
	}
	tlsCfg.Certificates = []tls.Certificate{pair}
	return nil
}

func readPEMFile(v envValue) ([]byte, error) {
	// nosemgrep: go_filesystem_rule-fileread -- v.value is an operator-configured OTEL_EXPORTER_OTLP certificate path from the process environment, never request input.
	data, err := os.ReadFile(v.value)
	if err != nil {
		return nil, fmt.Errorf("%s: cannot read %q: %w", v.name, v.value, err)
	}
	if len(bytes.TrimSpace(data)) == 0 {
		return nil, fmt.Errorf("%s: %q is empty", v.name, v.value)
	}
	return data, nil
}

func clientTLSConfig(cfg Config) (*tls.Config, error) {
	if cfg.tlsEnv.empty() {
		return &tls.Config{MinVersion: tls.VersionTLS12}, nil
	}
	tlsCfg, err := cfg.tlsEnv.tlsConfig()
	if err != nil {
		return nil, err
	}
	if tlsCfg.MinVersion < tls.VersionTLS12 {
		tlsCfg.MinVersion = tls.VersionTLS12
	}
	return tlsCfg, nil
}
