package agenthistory

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
)

// Hash is the fingerprint of a configuration: two snapshots with the same hash configure the agent identically
// (slices are sorted by Normalize, secrets are only fingerprints). Evaluations and promotions are tied to it, not
// to a version number, so a version restored later that equals an older one carries the same evidence.
func Hash(c Config) string {
	b, err := json.Marshal(c.Normalize())
	if err != nil {
		return ""
	}
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}
