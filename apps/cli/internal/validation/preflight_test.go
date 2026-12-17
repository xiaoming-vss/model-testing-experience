package validation

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestDetailedPreflight(t *testing.T) {
	const frozen = `{"caseNames":{"testPoints":[{"id":"TP1"}],"acceptanceCriteria":[{"id":"AC1","expected":"saved","pointIds":["TP1"]}]},"historyCasePlanning":{"currentCases":[]}}`
	const artifact = `{"cases":[{"case_id":"T","test_steps":["save"],"expected_results":["saved"],"sourcePoints":[{"stage":"case_names","pointId":"TP1"}]}],"historicalCaseFindings":[],"acceptanceEvidence":[{"id":"AC1","expected":"saved","pointIds":["TP1"],"status":"mapped","evidence":[{"assertionId":"AC1.1","assertion":"ok","caseId":"T","step":1,"action":"save","expected":"saved"}]}]}`
	c, err := Freeze(map[string]any{"outputSchema": "{}", "stage": "detailed_cases", "inputs": frozen})
	if err != nil {
		t.Fatal(err)
	}
	if issue := c.Validate(artifact); issue != "" {
		t.Fatal(issue)
	}
	encoded, _ := json.Marshal(c)
	if strings.Contains(string(encoded), "saved") || strings.Contains(string(encoded), "TP1") {
		t.Fatal("stored material")
	}
	for _, tc := range []struct{ before, after, problem string }{
		{`"historicalCaseFindings":[],`, "", "historicalCaseFindings"},
		{`"TP1"`, `"wrong"`, "sourcePoints"},
		{`"test_steps":["save"]`, `"test_steps":[]`, "pair every"},
		{`"status":`, `"conditionId":"AC1","status":`, "preserve frozen"},
		{`"step":1`, `"step":0`, "1-based"},
		{`"action":"save"`, `"action":"other"`, "action/expected"},
		{`"assertionId":"AC1.1"`, `"assertionId":"AC1.2"`, "assertionId"},
		{`"acceptanceEvidence"`, `"omitted"`, "every frozen"},
	} {
		if got := c.Validate(strings.Replace(artifact, tc.before, tc.after, 1)); !strings.Contains(got, tc.problem) {
			t.Errorf("%s got %q", tc.before, got)
		}
	}
	const reuse = `{"cases":[],"historicalCaseFindings":[{"caseId":"H","decision":"reuse","pointRefs":[{"stage":"case_names","pointId":"TP1"}]}],"acceptanceEvidence":[{"id":"AC1","expected":"saved","pointIds":["TP1"],"status":"historical","historicalCaseId":"H","evidence":[]}]}`
	if got := c.Validate(reuse); got != "" {
		t.Fatal(got)
	}
	c.Points[Fingerprint("TP2")] = true
	if got := c.Validate(artifact); !strings.Contains(got, "1 frozen") {
		t.Fatal(got)
	}
}

func TestFrozenSchemaReferences(t *testing.T) {
	schema := `{"type":"object","required":["items"],"additionalProperties":false,"properties":{"items":{"type":"array","minItems":1,"items":{"$ref":"#/$defs/item"}}},"$defs":{"item":{"type":"object","required":["name"],"properties":{"name":{"type":"string","minLength":1}}}}}`
	c, err := Freeze(map[string]any{"inputs": `{"revision":{"parent":"{\"items\":[{\"name\":\"old\"}]}"}}`, "outputSchema": schema})
	if err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{`{}`, `{"items":[]}`, `{"items":[{}]}`, `{"items":[{"name":""}]}`, `{"items":[{"name":"old"}]}`, `{"items":[{"name":"new"}],"extra":null}`} {
		if c.Validate(bad) == "" {
			t.Errorf("accepted %s", bad)
		}
	}
	if got := c.Validate(`{"items":[{"name":"新"}]}`); got != "" {
		t.Fatal(got)
	}
}

func TestPointCriteriaUseFrozenBlocks(t *testing.T) {
	c, err := Freeze(map[string]any{"stage": "case_names", "outputSchema": "{}", "inputs": `{"material":{"materialBlocks":[{"id":"B1"}]}}`})
	if err != nil {
		t.Fatal(err)
	}
	good := `{"testPoints":[{"id":"P1"}],"acceptanceCriteria":[{"id":"A","pointIds":["P1"],"materialBlockIds":["B1"]}]}`
	if msg := c.Validate(good); msg != "" {
		t.Fatal(msg)
	}
	for _, bad := range []string{strings.Replace(good, "B1", "B2", 1), strings.Replace(good, "P1", "P2", 1), strings.Replace(good, `["P1"]`, `[]`, 1)} {
		if msg := c.Validate(bad); msg == "" {
			t.Fatal("accepted broken criterion")
		}
	}
}

func TestPendingOnlyPointDoesNotRequireCoverage(t *testing.T) {
	const frozen = `{"caseNames":{"testPoints":[{"id":"P1","materialBlockIds":["B"]}],"acceptanceCriteria":[{"id":"G","pointIds":["P1"],"materialBlockIds":["B"]}]}}`
	const artifact = `{"cases":[],"pendingConfirmations":[{"blockId":"B","items":["text"]}],"acceptanceEvidence":[{"id":"G","pointIds":["P1"],"materialBlockIds":["B"],"status":"pending","evidence":[]}]}`
	c, err := Freeze(map[string]any{"stage": "detailed_cases", "outputSchema": "{}", "inputs": frozen})
	if err != nil {
		t.Fatal(err)
	}
	if msg := c.Validate(artifact); msg != "" {
		t.Fatal(msg)
	}
	if msg := c.Validate(strings.Replace(artifact, "pendingConfirmations", "missing", 1)); !strings.Contains(msg, "pendingConfirmations") {
		t.Fatal(msg)
	}
	c.PointBlocks[Fingerprint("P1")] = append(c.PointBlocks[Fingerprint("P1")], Fingerprint("confirmed"))
	if msg := c.Validate(artifact); !strings.Contains(msg, "1 frozen") {
		t.Fatal(msg)
	}
}
