package validation

import (
	"strings"
	"testing"
)

func TestCanonicalRulePacket(t *testing.T) {
	instructions := "\u89c4\u5219 <&> \"\n\u2028\u2029\\u2028"
	data := map[string]any{"attemptId": strings.Repeat("a", 64), "skill": "skill", "instructions": instructions, "outputSchema": "{}", "inputs": `{"material":{}}`, "rulesHash": "9cca48ac66dd03232dab3ac24934bb58c9c08b8f668d9629a04e7e80d86475cc", "requirementId": "R", "stage": "case_names"}
	flags := map[string]string{"requirement": "R", "stage": "case_names"}
	if !ValidPacket(data, flags) {
		t.Fatal("digest differs from platform")
	}
	for key, value := range map[string]string{"stage": "detailed_cases", "requirementId": "S", "attemptId": "bad", "inputs": "broken", "skill": "other", "instructions": "changed", "outputSchema": "[]", "rulesHash": "stale"} {
		previous := data[key]
		data[key] = value
		if ValidPacket(data, flags) {
			t.Errorf("accepted modified %s", key)
		}
		data[key] = previous
	}

	flags["candidate"] = "C"
	flags["snapshot"] = "S"
	if ValidPacket(data, flags) {
		t.Fatal("missing revision accepted")
	}
	data["inputs"] = `{"material":{},"revision":{"parent":"original","check":{"candidateId":"C","snapshotId":"S","state":"ready"}}}`
	if !ValidPacket(data, flags) {
		t.Fatal("revision rejected")
	}
	flags["snapshot"] = "old"
	if ValidPacket(data, flags) {
		t.Fatal("stale snapshot accepted")
	}
}
