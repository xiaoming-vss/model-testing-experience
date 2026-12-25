package validation

import (
	"encoding/json"

	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
)

func TestFrozenSchemaReferences(t *testing.T) {
	schema := `{"type":"object","required":["items"],"additionalProperties":false,"properties":{"items":{"type":"array","minItems":1,"items":{"$ref":"#/$defs/item"}}},"$defs":{"item":{"type":"object","required":["name"],"properties":{"name":{"type":"string","minLength":1}}}}}`
	var schemaObj map[string]any
	if err := json.Unmarshal([]byte(schema), &schemaObj); err != nil {
		t.Fatal(err)
	}
	c := Constraints{Schema: schemaObj, Version: ContractVersion, Stage: "requirement_analysis", Parent: Fingerprint(map[string]any{"items": []any{map[string]any{"name": "old"}}})}
	for _, bad := range []string{`{}`, `{"items":[]}`, `{"items":[{}]}`, `{"items":[{"name":""}]}`, `{"items":[{"name":"old"}]}`, `{"items":[{"name":"new"}],"extra":null}`} {
		if c.Validate(bad) == "" {
			t.Errorf("accepted %s", bad)
		}
	}
	if got := c.Validate(`{"items":[{"name":"新"}]}`); got != "" {
		t.Fatal(got)
	}
}

func detailed(t *testing.T, point string) Constraints {
	t.Helper()
	schema, err := catalog.FunctionalSchema("detailed_cases")
	if err != nil {
		t.Fatal(err)
	}
	schema["required"] = []string{"cases", "assertionEvidence"}
	props := obj(schema["properties"])
	for _, k := range []string{"assertionEvidence", "historicalCaseFindings", "pendingConfirmations", "pendingTestPoints"} {
		props[k] = map[string]any{"type": "array"}
	}
	fields := obj(obj(obj(schema["$defs"])["case"])["properties"])
	fields["sourcePoints"] = map[string]any{"type": "array"}
	fields["case_id"] = map[string]any{"type": "string"}
	raw, _ := json.Marshal(schema)
	inputs := `{"historyCasePlanning":{},"material":{"functions":[{"sections":[{"items":[{"status":"unconfirmed","materialBlockIds":["B2"],"text":"pending item"}]}]}]},"caseNames":{"schemaVersion":"2.0","testPoints":[` + point + `]}}`
	c, err := Freeze(map[string]any{"stage": "detailed_cases", "inputs": inputs, "outputSchema": string(raw)})
	if err != nil {
		t.Fatal(err)
	}
	return c
}

const frozenPointJSON = `{"id":"tp-1","title":"private-title","materialBlockIds":["B1"],"assertions":[{"id":"tp-1.a1","check":"saved","materialBlockIds":["B1"]}]}`
const mappedJSON = `{"historicalCaseFindings":[],"cases":[{"case_id":"C","case_module":"save","case_title":"show","case_type":"功能测试","priority":"2","precondition":[],"test_steps":["save"],"expected_results":["saved"],"sourcePoints":[{"stage":"case_names","pointId":"tp-1"}],"stepIds":["s1"]}],"assertionEvidence":[{"assertionId":"tp-1.a1","pointId":"tp-1","check":"saved","materialBlockIds":["B1"],"status":"mapped","evidence":[{"caseId":"C","step":1,"stepId":"s1","action":"save","expected":"saved"}]}]}`

func TestAssertionBindings(t *testing.T) {
	c := detailed(t, frozenPointJSON)
	if msg := c.Validate(mappedJSON); msg != "" {
		t.Fatal(msg)
	}
	raw, _ := json.Marshal(c)
	for _, secret := range []string{"saved", "tp-1", "private-title", "pending item"} {
		if strings.Contains(string(raw), secret) {
			t.Fatal("checkpoint retained input")
		}
	}
	for _, pair := range [][2]string{
		{`"historicalCaseFindings":[],`, ""}, {`"step":1`, `"step":2`}, {`"stepId":"s1"`, `"stepId":"s2"`}, {`"expected":"saved"`, `"expected":"wrong"`},
		{`"check":"saved"`, `"check":"wrong"`}, {"tp-1.a1", "tp-1.a2"}, {"assertionEvidence", "removed"}, {"B1", "B2"}, {`"pointId":"tp-1"`, `"pointId":"wrong"`},
		{`"status":"mapped"`, `"status":"mapped","reviewReason":"open"`}, {`"action":"save"`, `"action":"save","rebind":true`},
	} {
		if c.Validate(strings.Replace(mappedJSON, pair[0], pair[1], 1)) == "" {
			t.Errorf("accepted %s", pair[1])
		}
	}
}

func TestEvidenceStates(t *testing.T) {
	const evidence = `{"assertionId":"tp-1.a1","pointId":"tp-1","check":"saved","materialBlockIds":["B1"],"evidence":[],`
	const empty = `{"cases":[],"historicalCaseFindings":[],"assertionEvidence":[` + evidence
	const historical = `{"cases":[],"historicalCaseFindings":[{"caseId":"H","decision":"reuse","pointRefs":[{"stage":"case_names","pointId":"tp-1"}],"coveredAssertionIds":["tp-1.a1"]}],"assertionEvidence":[` + evidence + `"status":"historical","historicalCaseId":"H"}]}`
	c := detailed(t, frozenPointJSON)
	if msg := c.Validate(historical); msg != "" {
		t.Fatal(msg)
	}
	if c.Validate(strings.Replace(historical, "coveredAssertionIds", "missing", 1)) == "" {
		t.Fatal("missing history coverage")
	}
	c = detailed(t, strings.Replace(frozenPointJSON, `"check":`, `"needsReview":true,"check":`, 1))
	if c.Validate(mappedJSON) == "" || c.Validate(strings.Replace(mappedJSON, "mapped", "needs_review", 1)) != "" {
		t.Fatal("review status")
	}
	c = detailed(t, strings.Replace(frozenPointJSON, `"check":`, `"exclusionReason":"not applicable","check":`, 1))
	doc := empty + `"status":"excluded","exclusionReason":"not applicable"}]}`
	if msg := c.Validate(doc); msg != "" {
		t.Fatal(msg)
	}
	if c.Validate(strings.Replace(doc, "not applicable", "changed", 1)) == "" {
		t.Fatal("changed exclusion")
	}
	c = detailed(t, strings.ReplaceAll(frozenPointJSON, "B1", "B2"))
	doc = strings.ReplaceAll(empty+`"status":"pending"}],"pendingConfirmations":[{"blockId":"B2","items":["pending item"]}]}`, "B1", "B2")
	if msg := c.Validate(doc); msg != "" {
		t.Fatal(msg)
	}
	if c.Validate(strings.Replace(doc, "pending item", "changed", 1)) == "" {
		t.Fatal("changed pending text")
	}
}

func TestContractDrift(t *testing.T) {
	for _, stage := range []string{"requirement_analysis", "case_names", "detailed_cases"} {
		base, err := catalog.FunctionalSchema(stage)
		if err != nil {
			t.Fatal(err)
		}
		wire, _ := catalog.FunctionalSchema(stage)
		if !compatibleSchema(stage, base, wire) {
			t.Fatal(stage)
		}
		delete(obj(wire["$defs"]), "text")
		if compatibleSchema(stage, base, wire) {
			t.Fatal("accepted nested drift", stage)
		}
	}
}
