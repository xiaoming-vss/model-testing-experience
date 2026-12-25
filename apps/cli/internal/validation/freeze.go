package validation

import (
	"encoding/json"
	"fmt"
	"reflect"
	"slices"

	"mtx.local/cli/internal/catalog"
)

const ContractVersion = "2.0"

type ids map[string]bool

func (set ids) contains(id any) bool { return set[Fingerprint(id)] }
func (set ids) includes(list []any) bool {
	return !slices.ContainsFunc(list, func(v any) bool { return !set.contains(v) })
}
func keys(rows []any) ids {
	set := ids{}
	for _, row := range rows {
		set[Fingerprint(obj(row)["id"])] = true
	}
	return set
}

// Persist only hashes of upstream identifiers, text and evidence, never raw material.
type Constraints struct {
	Version, Stage, Digest, Parent string
	Schema                         map[string]any
	References                     map[string]ids
	Points                         map[string]frozenPoint
	Assertions                     map[string]frozenAssertion
	Pending                        map[string]string
	History                        bool
}
type frozenPoint struct {
	Blocks                 []string
	Title, ActiveIDs       string
	Confirmed, AllExcluded bool
}
type frozenAssertion struct {
	Point, Content, Exclusion string
	Review                    bool
}

func assertionContent(check, blocks any) string { return Fingerprint([]any{check, blocks}) }

func Freeze(packet map[string]any) (Constraints, error) {
	var in map[string]any
	c := Constraints{Version: ContractVersion, Stage: str(packet["stage"]), Digest: str(packet["rulesHash"])}
	if json.Unmarshal([]byte(str(packet["outputSchema"])), &c.Schema) != nil || c.Schema == nil {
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
	base, err := catalog.FunctionalSchema(c.Stage)
	if err != nil {
		return c, err
	}
	if !compatibleSchema(c.Stage, base, c.Schema) {
		return c, fmt.Errorf("incompatible functional schema")
	}
	material := obj(in["material"])
	if material == nil {
		return c, fmt.Errorf("missing material")
	}
	c.References = map[string]ids{"materialBlockIds": keys(arr(material["materialBlocks"])), "materialQuestionIds": keys(arr(material["questions"]))}
	c.Pending = pendingItems(material)
	switch c.Stage {
	case "case_names":
		scope := obj(in["requirementAnalysis"])
		if scope == nil {
			return c, fmt.Errorf("missing analysis")
		}
		for field, group := range analysisRefs {
			c.References[field] = keys(arr(scope[group]))
		}
	case "detailed_cases":
		if !slices.Contains(arr(c.Schema["required"]), "assertionEvidence") {
			return c, fmt.Errorf("missing assertionEvidence")
		}
		c.History = obj(in["historyCasePlanning"]) != nil
		err = c.freezePoints(obj(in["caseNames"]))
		return c, err
	}
	return c, nil
}

func pendingItems(material map[string]any) map[string]string {
	confirmed := ids{}
	texts := map[string][]string{}
	for _, f := range arr(material["functions"]) {
		for _, s := range arr(obj(f)["sections"]) {
			for _, v := range arr(obj(s)["items"]) {
				item := obj(v)
				for _, b := range arr(item["materialBlockIds"]) {
					key := Fingerprint(b)
					switch item["status"] {
					case "confirmed":
						confirmed[key] = true
					case "unconfirmed":
						text := str(item["text"])
						if !slices.Contains(texts[key], text) {
							texts[key] = append(texts[key], text)
						}
					}
				}
			}
		}
	}
	result := map[string]string{}
	for k, v := range texts {
		if !confirmed[k] {
			result[k] = Fingerprint(v)
		}
	}
	return result
}

func (c *Constraints) freezePoints(points map[string]any) error {
	if points["schemaVersion"] != ContractVersion || arr(points["testPoints"]) == nil {
		return fmt.Errorf("expected v2 test points")
	}
	c.Points = map[string]frozenPoint{}
	c.Assertions = map[string]frozenAssertion{}
	for _, v := range arr(points["testPoints"]) {
		p := obj(v)
		id := Fingerprint(p["id"])
		if _, exists := c.Points[id]; exists || len(arr(p["assertions"])) == 0 {
			return fmt.Errorf("invalid frozen point")
		}
		fp := frozenPoint{Title: Fingerprint(p["title"]), Confirmed: str(obj(p["confirmedCriteria"])["expectedResult"]) != ""}
		for _, b := range arr(p["materialBlockIds"]) {
			fp.Blocks = append(fp.Blocks, Fingerprint(b))
		}
		active := []string{}
		for _, v := range arr(p["assertions"]) {
			a := obj(v)
			key := Fingerprint(a["id"])
			if _, exists := c.Assertions[key]; exists {
				return fmt.Errorf("duplicate frozen assertion")
			}
			frozen := frozenAssertion{Point: id, Content: assertionContent(a["check"], a["materialBlockIds"]), Review: a["needsReview"] == true}
			if reason, ok := a["exclusionReason"]; ok {
				frozen.Exclusion = Fingerprint(reason)
			} else {
				active = append(active, str(a["id"]))
			}
			c.Assertions[key] = frozen
		}
		fp.ActiveIDs = Fingerprint(active)
		fp.AllExcluded = len(active) == 0
		c.Points[id] = fp
	}
	return nil
}

// The platform can narrow the external projection (for example by hiding
// confirmedCriteria) but cannot weaken the shared nested field definitions.
func compatibleSchema(stage string, base, wire map[string]any) bool {
	if wire["type"] != "object" || wire["additionalProperties"] != false {
		return false
	}
	for _, k := range arr(base["required"]) {
		if !slices.Contains(arr(wire["required"]), k) {
			return false
		}
	}
	for k, field := range obj(base["properties"]) {
		if stage == "case_names" && (k == "reviewStatus" || k == "testPoints") || stage == "detailed_cases" && k == "removedCases" {
			continue
		}
		if !reflect.DeepEqual(field, obj(wire["properties"])[k]) {
			return false
		}
	}
	for name, definition := range obj(base["$defs"]) {
		got := obj(obj(wire["$defs"])[name])
		if stage == "detailed_cases" && name == "case" || stage == "case_names" && name == "point" {
			for _, key := range arr(obj(definition)["required"]) {
				if !slices.Contains(arr(got["required"]), key) {
					return false
				}
			}
			for field, rule := range obj(obj(definition)["properties"]) {
				if name == "point" && field == "confirmedCriteria" {
					continue
				}
				if !reflect.DeepEqual(rule, obj(got["properties"])[field]) {
					return false
				}
			}
		} else if !reflect.DeepEqual(definition, got) {
			return false
		}
	}
	return true
}
