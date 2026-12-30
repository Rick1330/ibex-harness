package relayfence

import (
	"context"
	"database/sql"
	"fmt"
	"net/url"
	"strings"
	"time"

	// Register the lib/pq "postgres" driver used by sql.Open.
	_ "github.com/lib/pq"
)

// RoleName is the NOLOGIN role the daemon must assume for every pooled
// connection; the login role must be a member (deployment prerequisite).
const RoleName = "ibex_evidence_relay"

const (
	relayMaxOpenConns = 4
	relayMaxIdleConns = 2
)

// OpenDB opens the pool with the relay role pinned per connection via the
// PostgreSQL startup option `-c role=ibex_evidence_relay`. Pinning at connect
// time (rather than a one-off SET ROLE on a pooled connection) keeps every
// pool connection inside the relay role, including after reconnects.
func OpenDB(ctx context.Context, dsn string, timeout time.Duration) (*sql.DB, error) {
	pinned, err := PinRole(dsn)
	if err != nil {
		return nil, err
	}
	return openPinned(ctx, "postgres", pinned, timeout)
}

func openPinned(ctx context.Context, driver, pinned string, timeout time.Duration) (*sql.DB, error) {
	db, err := sql.Open(driver, pinned)
	if err != nil {
		return nil, fmt.Errorf("relay: open postgres: %w", err)
	}
	db.SetMaxOpenConns(relayMaxOpenConns)
	db.SetMaxIdleConns(relayMaxIdleConns)
	pingCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	if err := db.PingContext(pingCtx); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("relay: postgres ping: %w", err)
	}
	if err := AssertRole(pingCtx, db); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

// PinRole returns dsn with the relay role appended as a startup option.
// Error messages intentionally never echo the DSN (it may contain credentials).
func PinRole(dsn string) (string, error) {
	dsn = strings.TrimSpace(dsn)
	if dsn == "" {
		return "", fmt.Errorf("relay: IBEX_RELAY_POSTGRES_DSN is empty")
	}
	option := "-c role=" + RoleName
	if strings.Contains(dsn, "://") {
		return pinRelayRoleURL(dsn, option)
	}
	if strings.Contains(dsn, "options=") {
		return "", fmt.Errorf("relay: keyword-form postgres DSN with an existing options parameter is not supported; use a postgres:// URL or remove options")
	}
	return dsn + " options='-c role=" + RoleName + "'", nil
}

func pinRelayRoleURL(dsn, option string) (string, error) {
	u, err := url.Parse(dsn)
	if err != nil {
		return "", fmt.Errorf("relay: invalid postgres DSN; use URL form postgres://user:pass@host:port/db")
	}
	q := u.Query()
	if existing := strings.TrimSpace(q.Get("options")); existing != "" {
		q.Set("options", existing+" "+option)
	} else {
		q.Set("options", option)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// AssertRole refuses to run unless the connection assumed the relay role.
// A login role that is not a member of ibex_evidence_relay fails here because
// PostgreSQL rejects the startup role change before the ping completes.
func AssertRole(ctx context.Context, db *sql.DB) error {
	var current string
	if err := db.QueryRowContext(ctx, `SELECT current_user`).Scan(&current); err != nil {
		return fmt.Errorf("relay: verify role: %w", err)
	}
	if current != RoleName {
		return fmt.Errorf("relay: connection assumed role %q, want %q; grant %s to the login role",
			current, RoleName, RoleName)
	}
	return nil
}
