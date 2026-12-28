package modelpolicy

import (
	"fmt"

	"github.com/Rick1330/ibex-harness/packages/redissub"
	"github.com/google/uuid"
)

// EventTypeModelPolicyUpdates names the Redis invalidation event family for
// model-policy updates.
const EventTypeModelPolicyUpdates = "model_policy_updates"

// ChannelPrefix is the Redis pub/sub channel prefix for model-policy updates.
const ChannelPrefix = EventTypeModelPolicyUpdates + ":"

// ChannelPattern is the PSUBSCRIBE pattern for all org model-policy channels.
const ChannelPattern = ChannelPrefix + "*"

// CurrentEventVersion is the InvalidateEvent.Version for this release.
const CurrentEventVersion = 1

var eventPolicy = redissub.EventPolicy{
	ErrPrefix: "modelpolicy", CurrentVersion: CurrentEventVersion, RequireEpoch: true,
}

// ChannelForOrg returns the pub/sub channel for one organization.
func ChannelForOrg(orgID uuid.UUID) string {
	return redissub.ChannelForOrg(ChannelPrefix, orgID)
}

// OrgIDFromChannel extracts the org UUID from model_policy_updates:{org_id}.
func OrgIDFromChannel(channel string) (uuid.UUID, error) {
	id, err := redissub.OrgIDFromChannel(ChannelPrefix, channel)
	if err != nil {
		return uuid.Nil, fmt.Errorf("modelpolicy: unexpected channel %q", channel)
	}
	return id, nil
}
