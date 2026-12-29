package relayfence

import (
	"context"
	"errors"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
)

func TestPinRelayRole_URLPreservesParamsAndPinsRole(t *testing.T) {
	pinned, err := PinRole("postgres://relay:pw@db:5432/ibex?sslmode=disable")
	if err != nil {
		t.Fatal(err)
	}
	u, err := url.Parse(pinned)
	if err != nil {
		t.Fatal(err)
	}
	if got := u.Query().Get("options"); got != "-c role=ibex_evidence_relay" {
		t.Fatalf("options: got %q", got)
	}
	if got := u.Query().Get("sslmode"); got != "disable" {
		t.Fatalf("sslmode lost: %q", got)
	}
	if u.User.String() != "relay:pw" || u.Path != "/ibex" {
		t.Fatalf("dsn rewritten unexpectedly: %s", pinned)
	}
}

func TestPinRelayRole_URLAppendsExistingOptions(t *testing.T) {
	pinned, err := PinRole("postgres://relay:pw@db:5432/ibex?options=-c%20statement_timeout%3D5000")
	if err != nil {
		t.Fatal(err)
	}
	u, err := url.Parse(pinned)
	if err != nil {
		t.Fatal(err)
	}
	got := u.Query().Get("options")
	if !strings.Contains(got, "statement_timeout=5000") || !strings.Contains(got, "-c role=ibex_evidence_relay") {
		t.Fatalf("options merge: got %q", got)
	}
}

func TestPinRelayRole_KeywordForm(t *testing.T) {
	pinned, err := PinRole("host=db port=5432 user=relay password=pw dbname=ibex sslmode=disable")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasSuffix(pinned, " options='-c role=ibex_evidence_relay'") {
		t.Fatalf("keyword pin: %s", pinned)
	}
}

func TestPinRelayRole_Rejections(t *testing.T) {
	if _, err := PinRole("   "); err == nil {
		t.Fatal("empty dsn must be rejected")
	}
	if _, err := PinRole("host=db options='-c statement_timeout=5000'"); err == nil {
		t.Fatal("keyword form with existing options must be rejected")
	}
}

func TestPinRelayRole_InvalidURLDoesNotLeakCredentials(t *testing.T) {
	_, err := PinRole("postgres://relay:supersecret@%zz/db")
	if err == nil {
		t.Fatal("invalid dsn must be rejected")
	}
	if strings.Contains(err.Error(), "supersecret") || strings.Contains(err.Error(), "%zz") {
		t.Fatalf("error leaks dsn material: %v", err)
	}
}

func TestAssertRelayRole(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })

	mock.ExpectQuery("SELECT current_user").
		WillReturnRows(sqlmock.NewRows([]string{"current_user"}).AddRow("ibex_evidence_relay"))
	if err := AssertRole(context.Background(), db); err != nil {
		t.Fatalf("relay role must pass: %v", err)
	}

	mock.ExpectQuery("SELECT current_user").
		WillReturnRows(sqlmock.NewRows([]string{"current_user"}).AddRow("ibex_app"))
	err = AssertRole(context.Background(), db)
	if err == nil || !strings.Contains(err.Error(), "ibex_evidence_relay") {
		t.Fatalf("unexpected role must fail closed, got %v", err)
	}
}

func TestOpenRelayDB_EmptyDSNFailsClosed(t *testing.T) {
	if _, err := OpenDB(context.Background(), "   ", time.Second); err == nil {
		t.Fatal("empty DSN must fail closed")
	}
}

func TestAssertRelayRole_QueryErrorIsWrapped(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	mock.ExpectQuery("SELECT current_user").WillReturnError(errors.New("connection reset"))
	if err := AssertRole(context.Background(), db); err == nil {
		t.Fatal("query failure must surface")
	}
}
