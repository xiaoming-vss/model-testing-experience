package validation

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strings"
)

// The platform hashes [skill, instructions, schema] with UTF-8 and sorted schema
// keys. Keep the exact canonical schema bytes sent by the platform.
func RulesDigest(skill, instructions, schema string) string {
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	// Python keeps U+2028 and U+2029 literal. Split on those runes so a
	// backslash followed by the six-character escape is never rewritten.
	quote := func(value string) string {
		var out strings.Builder
		start := 0
		for i, r := range value {
			if r != '\u2028' && r != '\u2029' {
				continue
			}
			buf.Reset()
			_ = encoder.Encode(value[start:i])
			out.Write(buf.Bytes()[1 : buf.Len()-2])
			out.WriteRune(r)
			start = i + len(string(r))
		}
		buf.Reset()
		_ = encoder.Encode(value[start:])
		out.Write(buf.Bytes()[1 : buf.Len()-2])
		return out.String()
	}
	raw := `["` + quote(skill) + `","` + quote(instructions) + `",` + schema + `]`
	digest := sha256.Sum256([]byte(raw))
	return hex.EncodeToString(digest[:])
}

func ValidPacket(data map[string]any, flags map[string]string) bool {
	skill, _ := data["skill"].(string)
	instructions, _ := data["instructions"].(string)
	schema, _ := data["outputSchema"].(string)
	inputs, _ := data["inputs"].(string)
	attempt, _ := data["attemptId"].(string)
	if data["requirementId"] != flags["requirement"] || data["stage"] != flags["stage"] || !externalAttempt.MatchString(attempt) ||
		skill == "" || instructions == "" || !json.Valid([]byte(schema)) || !json.Valid([]byte(inputs)) {
		return false
	}
	if data["rulesHash"] != RulesDigest(skill, instructions, schema) {
		return false
	}
	var packet struct {
		Material json.RawMessage
		Revision *struct {
			Check  struct{ CandidateId, SnapshotId, State string }
			Parent string
		}
	}
	if json.Unmarshal([]byte(inputs), &packet) != nil || len(packet.Material) == 0 || packet.Material[0] != '{' {
		return false
	}
	if flags["candidate"] == "" {
		return packet.Revision == nil
	}
	revision := packet.Revision
	return revision != nil && revision.Parent != "" && revision.Check.State == "ready" &&
		revision.Check.CandidateId == flags["candidate"] && revision.Check.SnapshotId == flags["snapshot"]

}
