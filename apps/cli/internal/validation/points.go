package validation

import (
	"fmt"
	"regexp"
	"strings"
)

var analysisRefs = map[string]string{"testObjectIds": "testObjects", "impactAreaIds": "impactAreas", "riskIds": "risks", "scopeQuestionIds": "openQuestions"}

func (c Constraints) validateScope(out map[string]any) string {
	blocks := c.References["materialBlockIds"]
	refs := map[string]ids{"sourceBlockIds": blocks, "sourceQuestionIds": c.References["materialQuestionIds"]}
	for field, group := range analysisRefs {
		rows := arr(out[group])
		refs[field] = keys(rows)
		if len(refs[field]) != len(rows) {
			return group + ": duplicate id"
		}
	}
	covered := ids{}
	for _, group := range analysisRefs {
		for i, v := range arr(out[group]) {
			row := obj(v)
			for field, valid := range refs {
				if !valid.includes(arr(row[field])) {
					return fmt.Sprintf("%s[%d].%s: unknown reference", group, i, field)
				}
			}
			for _, b := range arr(row["sourceBlockIds"]) {
				covered[Fingerprint(b)] = true
			}
		}
	}
	for i, v := range arr(out["nonTestableBlocks"]) {
		key := Fingerprint(obj(v)["blockId"])
		if !blocks[key] || covered[key] {
			return fmt.Sprintf("nonTestableBlocks[%d]: unknown, repeated or already covered block", i)
		}
		covered[key] = true
	}
	if len(covered) != len(blocks) {
		return "scope: account for every material block, including nonTestableBlocks"
	}
	return ""
}

var assertionNumber = regexp.MustCompile("^[1-9][0-9]*$")

func (c Constraints) onlyPending(refs []any) bool {
	for _, ref := range refs {
		if _, ok := c.Pending[Fingerprint(ref)]; !ok {
			return false
		}
	}
	return len(refs) > 0
}

func (c Constraints) validatePoints(out map[string]any) string {
	points := map[string]bool{}
	assertions := map[string]bool{}
	if out["reviewStatus"] != "self_review_only" || len(arr(out["testPoints"])) == 0 {
		return "testPoints: external proposals require points and self_review_only"
	}
	for _, group := range []string{"testPoints", "reviewIssues"} {
		for i, v := range arr(out[group]) {
			row := obj(v)
			path := fmt.Sprintf("%s[%d]", group, i)
			count := 0
			for field, valid := range c.References {
				refs := arr(row[field])
				if !valid.includes(refs) {
					return path + "." + field + ": unknown frozen reference"
				}
				count += len(refs)
			}
			if group == "reviewIssues" {
				target := str(row["targetId"])
				valid := row["targetType"] == "missing" && row["targetId"] == nil && row["kind"] == "missing" ||
					row["kind"] != "missing" && (row["targetType"] == "testPoint" && points[target] || row["targetType"] == "assertion" && assertions[target])
				if !valid || count == 0 {
					return path + ": invalid target or missing source"
				}
				continue
			}
			pid := str(row["id"])
			if pid == "" || points[pid] {
				return path + ".id: missing or duplicate"
			}
			points[pid] = true
			if _, ok := row["confirmedCriteria"]; ok {
				return path + ": external output cannot confirm criteria"
			}
			blocks := ids{}
			for _, ref := range arr(row["materialBlockIds"]) {
				blocks[Fingerprint(ref)] = true
			}
			if c.onlyPending(arr(row["materialBlockIds"])) {
				return path + ": only unconfirmed sources"
			}
			if len(arr(row["assertions"])) == 0 {
				return path + ": assertions required"
			}
			for j, item := range arr(row["assertions"]) {
				a := obj(item)
				aid := str(a["id"])
				prefix := fmt.Sprintf("%s.assertions[%d]", path, j)
				number, ok := strings.CutPrefix(aid, pid+".a")
				if !ok || !assertionNumber.MatchString(number) || assertions[aid] {
					return prefix + ".id: expected unique pointId.aN"
				}
				assertions[aid] = true
				refs := arr(a["materialBlockIds"])
				if len(refs) == 0 || !blocks.includes(refs) {
					return prefix + ".materialBlockIds: expected sources of this point"
				}
				_, excluded := a["exclusionReason"]
				if !excluded && c.onlyPending(refs) {
					return prefix + ": only unconfirmed sources"
				}
				if a["reviewReason"] != nil && a["needsReview"] != true || excluded && a["needsReview"] == true {
					return prefix + ": inconsistent review status"
				}
			}
		}
	}
	return ""
}
