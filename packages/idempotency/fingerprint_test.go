package idempotency

import (
	"encoding/json"
	"os"
	"testing"
)

// vectorsPath is the single cross-language contract file: the Python adapter
// (packages/ibex_idempotency) and this package both read it, so a
// canonicalization change that only one runtime makes fails here.
const vectorsPath = "../../engineering/architecture-v2/contracts/request-idempotency-core-v1-vectors.json"

type vectorRequest struct {
	Contract string          `json:"contract"`
	Method   string          `json:"method"`
	Path     string          `json:"path"`
	Payload  json.RawMessage `json:"payload"`
}

type vectorDocument struct {
	Vectors []struct {
		Name          string          `json:"name"`
		Request       json.RawMessage `json:"request"`
		CanonicalUTF8 string          `json:"canonical_utf8"`
		SHA256        string          `json:"sha256"`
	} `json:"vectors"`
	Rejected []struct {
		Name    string          `json:"name"`
		Request json.RawMessage `json:"request"`
	} `json:"rejected"`
}

func loadVectorDocument(t *testing.T) vectorDocument {
	t.Helper()
	raw, err := os.ReadFile(vectorsPath)
	if err != nil {
		t.Fatalf("read contract vectors: %v", err)
	}
	var doc vectorDocument
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("parse contract vectors: %v", err)
	}
	if len(doc.Vectors) == 0 {
		t.Fatal("contract vectors are empty")
	}
	return doc
}

func decodeVectorRequest(t *testing.T, raw json.RawMessage) vectorRequest {
	t.Helper()
	var request vectorRequest
	if err := json.Unmarshal(raw, &request); err != nil {
		t.Fatalf("parse vector request: %v", err)
	}
	if request.Contract != Contract {
		t.Fatalf("vector contract = %q, want %q", request.Contract, Contract)
	}
	return request
}

func TestUnit_FingerprintContractVectors(t *testing.T) {
	doc := loadVectorDocument(t)
	for _, vector := range doc.Vectors {
		t.Run(vector.Name, func(t *testing.T) {
			request := decodeVectorRequest(t, vector.Request)
			canonical, err := CanonicalRequestBytes(request.Method, request.Path, request.Payload)
			if err != nil {
				t.Fatalf("canonical bytes: %v", err)
			}
			if string(canonical) != vector.CanonicalUTF8 {
				t.Fatalf("canonical bytes mismatch:\n got %s\nwant %s", canonical, vector.CanonicalUTF8)
			}
			fingerprint, err := FingerprintRequest(request.Method, request.Path, request.Payload)
			if err != nil {
				t.Fatalf("fingerprint: %v", err)
			}
			if string(fingerprint) != vector.SHA256 {
				t.Fatalf("fingerprint = %q, want %q", fingerprint, vector.SHA256)
			}
		})
	}
}

func TestUnit_FingerprintContractRejections(t *testing.T) {
	doc := loadVectorDocument(t)
	for _, vector := range doc.Rejected {
		t.Run(vector.Name, func(t *testing.T) {
			request := decodeVectorRequest(t, vector.Request)
			if _, err := CanonicalRequestBytes(request.Method, request.Path, request.Payload); err == nil {
				t.Fatal("expected a rejection outside the I-JSON range")
			}
		})
	}
}

func TestUnit_FingerprintRejectsUnsupportedPayloads(t *testing.T) {
	cases := map[string]json.RawMessage{
		"duplicate keys": json.RawMessage(`{"a":1,"a":2}`),
		"invalid json":   json.RawMessage(`{"a":`),
		"trailing data":  json.RawMessage(`{} {}`),
		"invalid utf-8":  json.RawMessage("{\"a\":\"\xff\"}"),
	}
	for name, payload := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := CanonicalRequestBytes("POST", "/p", payload); err == nil {
				t.Fatal("expected an error")
			}
		})
	}
}

func TestUnit_FingerprintNullPayload(t *testing.T) {
	canonical, err := CanonicalRequestBytes("post", "/p", nil)
	if err != nil {
		t.Fatalf("canonical bytes: %v", err)
	}
	want := `{"contract":"request-idempotency-core.v1","method":"POST","path":"/p","payload":null}`
	if string(canonical) != want {
		t.Fatalf("canonical = %s, want %s", canonical, want)
	}
}
