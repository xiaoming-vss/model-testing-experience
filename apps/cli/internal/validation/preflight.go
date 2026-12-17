package validation

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"unicode/utf8"
)

func Digest(s string) string   { v := sha256.Sum256([]byte(s)); return hex.EncodeToString(v[:]) }
func Fingerprint(v any) string { b, _ := json.Marshal(v); return Digest(string(b)) }
func obj(v any) map[string]any { m, _ := v.(map[string]any); return m }
func arr(v any) []any          { a, _ := v.([]any); return a }
func str(v any) string         { s, _ := v.(string); return s }

// Only retain structural constraints and digests, never the material or the parent's content.
type Constraints struct {
	Blocks      map[string]bool
	Digest      string
	Schema      map[string]any
	Points      map[string]bool
	PointBlocks map[string][]string `json:",omitempty"`
	Criteria    map[string]string
	History     bool
	Parent      string
}

func Freeze(packet map[string]any) (Constraints, error) {
	var in map[string]any
	var c Constraints
	c.Digest = str(packet["rulesHash"])
	if err := json.Unmarshal([]byte(str(packet["outputSchema"])), &c.Schema); err != nil || c.Schema == nil {
		return c, fmt.Errorf("invalid output schema")
	}
	if err := json.Unmarshal([]byte(str(packet["inputs"])), &in); err != nil {
		return c, err
	}
	if rev := obj(in["revision"]); rev != nil {
		var parent any
		if json.Unmarshal([]byte(str(rev["parent"])), &parent) == nil {
			c.Parent = Fingerprint(parent)
		}
	}
	if packet["stage"] == "case_names" {
		c.Blocks = map[string]bool{}
		for _, b := range arr(obj(in["material"])["materialBlocks"]) {
			c.Blocks[Fingerprint(obj(b)["id"])] = true
		}
	}
	if packet["stage"] != "detailed_cases" {
		return c, nil
	}
	c.History = obj(in["historyCasePlanning"]) != nil
	points := obj(in["caseNames"])
	if points == nil {
		return c, fmt.Errorf("missing frozen caseNames")
	}
	c.Points = map[string]bool{}
	c.PointBlocks = map[string][]string{}
	for _, p := range arr(points["testPoints"]) {
		id := Fingerprint(obj(p)["id"])
		c.Points[id] = true
		for _, block := range arr(obj(p)["materialBlockIds"]) {
			c.PointBlocks[id] = append(c.PointBlocks[id], Fingerprint(block))
		}
	}
	c.Criteria = map[string]string{}
	for _, x := range arr(points["acceptanceCriteria"]) {
		c.Criteria[Fingerprint(obj(x)["id"])] = Fingerprint(x)
	}
	return c, nil
}

// Validate the subset used by MTX output schemas. Domain decisions remain server-side.
func (c Constraints) shape(s map[string]any, v any, path string, depth int) string {
	if depth > 64 {
		return "schema nesting limit"
	}
	if ref := str(s["$ref"]); ref != "" {
		def := obj(obj(c.Schema["$defs"])[strings.TrimPrefix(ref, "#/$defs/")])
		if def == nil {
			return path + ": unsupported schema reference"
		}
		return c.shape(def, v, path, depth+1)
	}
	if val, ok := s["const"]; ok && Fingerprint(val) != Fingerprint(v) {
		return path + ": const mismatch"
	}
	if values := arr(s["enum"]); len(values) > 0 && !slices.ContainsFunc(values, func(x any) bool { return Fingerprint(x) == Fingerprint(v) }) {
		return path + ": invalid enum"
	}
	switch s["type"] {
	case "object":
		m := obj(v)
		if m == nil {
			return path + ": expected object"
		}
		fields := obj(s["properties"])
		for _, k := range arr(s["required"]) {
			if _, ok := m[str(k)]; !ok {
				return path + "." + str(k) + ": required"
			}
		}
		for k, x := range m {
			field, ok := fields[k]
			if !ok {
				if s["additionalProperties"] == false {
					return path + ": unexpected field; use outputSchema.properties"
				}
				continue
			}
			if msg := c.shape(obj(field), x, path+"."+k, depth+1); msg != "" {
				return msg
			}
		}
	case "array":
		a := arr(v)
		if a == nil {
			return path + ": expected array"
		}
		if n, _ := s["minItems"].(float64); float64(len(a)) < n {
			return path + ": too few items"
		}
		for j, x := range a {
			if msg := c.shape(obj(s["items"]), x, fmt.Sprintf("%s[%d]", path, j), depth+1); msg != "" {
				return msg
			}
		}
	case "string":
		text, ok := v.(string)
		if !ok {
			return path + ": expected string"
		}
		n := float64(utf8.RuneCountInString(text))
		min, _ := s["minLength"].(float64)
		max, _ := s["maxLength"].(float64)
		if n < min || max > 0 && n > max || s["pattern"] == `\S` && strings.TrimSpace(text) == "" {
			return path + ": invalid text length or blank text"
		}
	case "boolean":
		if _, ok := v.(bool); !ok {
			return path + ": expected boolean"
		}
	}
	return ""
}

func (c Constraints) Validate(raw string) string {
	var out map[string]any
	if json.Unmarshal([]byte(raw), &out) != nil || out == nil {
		return "expected JSON object"
	}
	if c.Schema == nil {
		return "missing rules; prepare first"
	}
	if msg := c.shape(c.Schema, out, "$", 0); msg != "" {
		return msg
	}
	if c.Parent == Fingerprint(out) {
		return "unchanged_revision: revise the parent before submitting"
	}
	if c.Blocks != nil {
		return c.validatePoints(out)
	}
	if c.Points == nil {
		return ""
	}
	if c.History && arr(out["historicalCaseFindings"]) == nil {
		return "historicalCaseFindings: include an array, even when empty"
	}
	cases := map[string]map[string]any{}
	links := map[string]map[string]bool{}
	covered := map[string]bool{}
	add := func(id string, refs []any) bool {
		if id == "" || links[id] != nil {
			return false
		}
		links[id] = map[string]bool{}
		for _, v := range refs {
			ref := obj(v)
			if ref["stage"] != "case_names" {
				continue
			}
			p := Fingerprint(ref["pointId"])
			if !c.Points[p] {
				return false
			}
			links[id][p] = true
			covered[p] = true
		}
		return true
	}
	for i, v := range arr(out["cases"]) {
		row := obj(v)
		id := str(row["case_id"])
		if !add(id, arr(row["sourcePoints"])) || len(links[id]) == 0 {
			return fmt.Sprintf("cases[%d]: check unique case_id and sourcePoints against caseNames", i)
		}
		if len(arr(row["test_steps"])) == 0 || len(arr(row["test_steps"])) != len(arr(row["expected_results"])) {
			return fmt.Sprintf("cases[%d]: pair every test step with one expected result", i)
		}
		cases[id] = row
	}
	for _, v := range arr(out["historicalCaseFindings"]) {
		row := obj(v)
		if row["decision"] == "reuse" || row["decision"] == "modify" {
			if !add(str(row["caseId"]), arr(row["pointRefs"])) {
				return "historicalCaseFindings: check caseId and pointRefs"
			}
		}
	}
	pendingBlocks := map[string]bool{}
	for _, row := range arr(out["pendingConfirmations"]) {
		pendingBlocks[Fingerprint(obj(row)["blockId"])] = true
	}
	pendingOnly := map[string]bool{}
	rows := arr(out["acceptanceEvidence"])
	if len(rows) != len(c.Criteria) {
		return "acceptanceEvidence: copy every frozen criterion exactly once"
	}
	seen := map[string]bool{}
	for i, v := range rows {
		row := obj(v)
		id := str(row["id"])
		path := fmt.Sprintf("acceptanceEvidence[%d]", i)
		frozen := map[string]any{}
		for k, x := range row {
			if k != "status" && k != "evidence" && k != "historicalCaseId" {
				frozen[k] = x
			}
		}
		if seen[id] || c.Criteria[Fingerprint(id)] != Fingerprint(frozen) {
			return path + ": preserve frozen fields exactly; do not add conditionId"
		}
		seen[id] = true
		points := arr(row["pointIds"])
		for _, point := range points {
			key := Fingerprint(point)
			previous, known := pendingOnly[key]
			pendingOnly[key] = row["status"] == "pending" && (!known || previous)
		}
		related := func(key string) bool {
			return slices.ContainsFunc(points, func(p any) bool { return links[key][Fingerprint(p)] })
		}
		evidence := arr(row["evidence"])
		if evidence == nil {
			return path + ".evidence: expected array"
		}
		if _, excluded := row["exclusionReason"]; excluded {
			if row["status"] != "excluded" || len(evidence) > 0 {
				return path + ": expected excluded with empty evidence"
			}
			continue
		}
		switch row["status"] {
		case "pending":
			blocks := arr(row["materialBlockIds"])
			if len(blocks) == 0 || slices.ContainsFunc(blocks, func(id any) bool { return !pendingBlocks[Fingerprint(id)] }) {
				return path + ": pending requires matching pendingConfirmations"
			}
			if len(evidence) > 0 || row["historicalCaseId"] != nil {
				return path + ": pending requires empty evidence and no historical link"
			}
		case "historical":
			key := str(row["historicalCaseId"])
			if len(evidence) > 0 || cases[key] != nil || !related(key) {
				return path + ": check historicalCaseId and pointRefs"
			}
		case "mapped", "needs_review":
			if len(evidence) == 0 {
				return path + ": missing step evidence"
			}
			for j, item := range evidence {
				link := obj(item)
				key := str(link["caseId"])
				step, _ := link["step"].(float64)
				steps := arr(cases[key]["test_steps"])
				expected := arr(cases[key]["expected_results"])
				if !related(key) || step < 1 || step > float64(len(steps)) || step != float64(int(step)) || link["assertionId"] != fmt.Sprintf("%s.%d", id, j+1) || strings.TrimSpace(str(link["assertion"])) == "" || str(link["action"]) != str(steps[int(step)-1]) || str(link["expected"]) != str(expected[int(step)-1]) {
					return fmt.Sprintf("%s.evidence[%d]: check assertionId, assertion, caseId, 1-based step and exact action/expected text", path, j)
				}
			}
		default:
			return path + ": invalid status"
		}
	}
	missing := 0
	for key := range c.Points {
		if !covered[key] && (!pendingOnly[key] || slices.ContainsFunc(c.PointBlocks[key], func(block string) bool { return !pendingBlocks[block] })) {
			missing++
		}
	}
	if missing > 0 {
		return fmt.Sprintf("source:cases.sourcePoints: %d frozen test points missing; submit the complete artifact", missing)
	}
	return ""
}

func (c Constraints) validatePoints(out map[string]any) string {
	points := map[string]bool{}
	for i, p := range arr(out["testPoints"]) {
		id := str(obj(p)["id"])
		if id == "" || points[id] {
			return fmt.Sprintf("testPoints[%d].id: missing or duplicate", i)
		}
		points[id] = true
	}
	seen := map[string]bool{}
	for i, x := range arr(out["acceptanceCriteria"]) {
		row := obj(x)
		id := str(row["id"])
		if id == "" || seen[id] {
			return fmt.Sprintf("acceptanceCriteria[%d].id: missing or duplicate", i)
		}
		seen[id] = true
		refs := arr(row["pointIds"])
		if (len(refs) == 0) != (row["exclusionReason"] != nil) {
			return fmt.Sprintf("acceptanceCriteria[%d]: use pointIds or an exclusionReason", i)
		}
		for _, ref := range refs {
			if !points[str(ref)] {
				return fmt.Sprintf("acceptanceCriteria[%d].pointIds: unknown point", i)
			}
		}
		for _, ref := range arr(row["materialBlockIds"]) {
			if !c.Blocks[Fingerprint(ref)] {
				return fmt.Sprintf("acceptanceCriteria[%d].materialBlockIds: unknown source", i)
			}
		}
	}
	return ""
}
