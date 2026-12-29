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

func newMockPinnedDriver(t *testing.T) (string, sqlmock.Sqlmock) {
	t.Helper()
	dsn := "relayfence_" + strings.ReplaceAll(t.Name(), "/", "_")
	db, mock, err := sqlmock.NewWithDSN(dsn, sqlmock.MonitorPingsOption(true))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return dsn, mock
}

func TestOpenPinned_UnknownDriverWrapsOpenError(t *testing.T) {
	_, err := openPinned(context.Background(), "relayfence-no-such-driver", "dsn", time.Second)
	if err == nil || !strings.Contains(err.Error(), "relay: open postgres:") {
		t.Fatalf("unknown driver must wrap open error, got %v", err)
	}
}

func TestOpenPinned_PingErrorClosesAndWraps(t *testing.T) {
	dsn, mock := newMockPinnedDriver(t)
	sentinel := errors.New("connection refused")
	mock.ExpectPing().WillReturnError(sentinel)

	db, err := openPinned(context.Background(), "sqlmock", dsn, time.Second)
	if db != nil {
		_ = db.Close()
		t.Fatal("ping failure must not return a db")
	}
	if !errors.Is(err, sentinel) || !strings.Contains(err.Error(), "relay: postgres ping:") {
		t.Fatalf("ping failure must wrap ping error, got %v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}

func TestOpenPinned_SuccessConfiguresPoolAndAssertsRole(t *testing.T) {
	dsn, mock := newMockPinnedDriver(t)
	mock.ExpectPing()
	mock.ExpectQuery(`SELECT current_user`).
		WillReturnRows(sqlmock.NewRows([]string{"current_user"}).AddRow(RoleName))

	db, err := openPinned(context.Background(), "sqlmock", dsn, time.Second)
	if err != nil {
		t.Fatalf("openPinned must succeed: %v", err)
	}
	if got := db.Stats().MaxOpenConnections; got != relayMaxOpenConns {
		_ = db.Close()
		t.Fatalf("MaxOpenConnections: got %d, want %d", got, relayMaxOpenConns)
	}
	_ = db.Close()
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}

func TestOpenPinned_WrongRoleFailsClosed(t *testing.T) {
	dsn, mock := newMockPinnedDriver(t)
	mock.ExpectPing()
	mock.ExpectQuery(`SELECT current_user`).
		WillReturnRows(sqlmock.NewRows([]string{"current_user"}).AddRow("ibex_app"))

	db, err := openPinned(context.Background(), "sqlmock", dsn, time.Second)
	if db != nil {
		_ = db.Close()
		t.Fatal("wrong role must not return a db")
	}
	if err == nil {
		t.Fatal("wrong-role openPinned must fail closed")
	}
	msg := err.Error()
	if !strings.Contains(msg, "connection assumed role") {
		t.Fatalf("wrong-role error missing phrase: %v", err)
	}
	if !strings.Contains(msg, RoleName) {
		t.Fatalf("wrong-role error missing role name: %v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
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
