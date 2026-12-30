// Package relayfence holds the evidence relay's shared PostgreSQL role-pinning
// and authoritative session lifecycle fence checks.
//
// The role-pinning helpers configure every pooled connection to assume the
// least-privilege NOLOGIN role ibex_evidence_relay and fail closed unless the
// connection actually assumed it. The session fence checker validates the
// tombstone/version fence for a claimed outbox row through the SECURITY DEFINER
// helper in migration 000047, which the relay role can execute but cannot read
// ibex_core.sessions directly.
//
// Both were extracted from services/relay so services other than the daemon
// (and tests) share one implementation of the relay's connection and fence
// contract.
package relayfence
