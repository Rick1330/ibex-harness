package evidenceoutbox

import (
	"fmt"

	"github.com/google/uuid"
)

// MaxRelayAllowlistEntries matches the SQL allowlist parser upper bound.
const MaxRelayAllowlistEntries = 256

// RelayAllowlist bounds the tenants and agents an evidence relay may act for.
// Both lists are required and use canonical, non-nil, unique UUIDs.
type RelayAllowlist struct {
	OrgIDs   []uuid.UUID
	AgentIDs []uuid.UUID
}

// Validate rejects missing, oversized, nil, or duplicate allowlist entries.
func (a RelayAllowlist) Validate() error {
	if err := validateAllowlistIDs("org_ids", a.OrgIDs); err != nil {
		return err
	}
	return validateAllowlistIDs("agent_ids", a.AgentIDs)
}

func validateAllowlistIDs(label string, ids []uuid.UUID) error {
	if len(ids) < 1 || len(ids) > MaxRelayAllowlistEntries {
		return fmt.Errorf(
			"evidenceoutbox: relay allowlist %s must contain between 1 and %d ids",
			label, MaxRelayAllowlistEntries,
		)
	}
	seen := make(map[uuid.UUID]struct{}, len(ids))
	for i, id := range ids {
		if id == uuid.Nil {
			return fmt.Errorf("evidenceoutbox: relay allowlist %s[%d] must not be the nil UUID", label, i)
		}
		if _, dup := seen[id]; dup {
			return fmt.Errorf("evidenceoutbox: relay allowlist %s[%d] duplicates %s", label, i, id)
		}
		seen[id] = struct{}{}
	}
	return nil
}

func (a RelayAllowlist) orgIDStrings() []string {
	return canonicalUUIDStrings(a.OrgIDs)
}

func (a RelayAllowlist) agentIDStrings() []string {
	return canonicalUUIDStrings(a.AgentIDs)
}

func canonicalUUIDStrings(ids []uuid.UUID) []string {
	out := make([]string, len(ids))
	for i, id := range ids {
		out[i] = id.String()
	}
	return out
}

func (a RelayAllowlist) clone() RelayAllowlist {
	return RelayAllowlist{
		OrgIDs:   append([]uuid.UUID(nil), a.OrgIDs...),
		AgentIDs: append([]uuid.UUID(nil), a.AgentIDs...),
	}
}
