package validation

import (
	"fmt"
	"slices"
	"strings"
)

func has(row map[string]any, key string) bool { _, ok := row[key]; return ok }
func only(row map[string]any, fields ...string) bool {
	for k := range row {
		if !slices.Contains(fields, k) {
			return false
		}
	}
	return true
}

func (c Constraints) checkEvidence(row map[string]any, v coverage) string {
	aid := Fingerprint(row["assertionId"])
	a, ok := c.Assertions[aid]
	if !ok || a.Point != Fingerprint(row["pointId"]) || a.Content != assertionContent(row["check"], row["materialBlockIds"]) ||
		!only(row, "assertionId", "pointId", "check", "materialBlockIds", "status", "evidence", "historicalCaseId", "exclusionReason", "reviewReason") {
		return "preserve assertionId, pointId, check and materialBlockIds"
	}
	links := arr(row["evidence"])
	status := str(row["status"])
	if links == nil || status != "historical" && has(row, "historicalCaseId") || has(row, "reviewReason") && strings.TrimSpace(str(row["reviewReason"])) == "" {
		return "invalid evidence list, history or review fields"
	}
	if a.Exclusion != "" && (status != "excluded" || a.Exclusion != Fingerprint(row["exclusionReason"])) {
		return "preserve upstream exclusion"
	}
	if status != "excluded" && has(row, "exclusionReason") {
		return "unexpected exclusionReason"
	}
	if v.deferred[a.Point] && a.Exclusion == "" && status != "pending" {
		return "deferred point requires pending assertions"
	}
	point := c.Points[a.Point]
	blocks := arr(row["materialBlockIds"])
	if status == "mapped" || status == "historical" {
		if a.Review || has(row, "reviewReason") || !point.Confirmed && c.onlyPending(blocks) {
			return "unresolved assertion cannot count as covered"
		}
	}
	switch status {
	case "excluded":
		if len(links) > 0 || strings.TrimSpace(str(row["exclusionReason"])) == "" {
			return "excluded requires a reason and empty evidence"
		}
	case "pending":
		if len(links) > 0 || point.Confirmed || !v.deferred[a.Point] && (len(blocks) == 0 || !v.pending.includes(blocks)) {
			return "pending requires pendingConfirmations or pendingTestPoints and empty evidence"
		}
	case "historical":
		id := str(row["historicalCaseId"])
		if len(links) > 0 || !v.links[id][a.Point] || !v.historical[id][aid] {
			return "check historicalCaseId, pointRefs and coveredAssertionIds"
		}
		v.active[a.Point] = true
	case "mapped", "needs_review":
		v.active[a.Point] = true
		return validateSteps(links, a.Point, status, v)
	default:
		return "unknown assertion status"
	}
	return ""
}

func validateSteps(links []any, point, status string, v coverage) string {
	if len(links) == 0 {
		return "missing step evidence"
	}
	type pair struct {
		id   string
		step int
	}
	seen := map[pair]bool{}
	for i, item := range links {
		link := obj(item)
		id := str(link["caseId"])
		step, _ := link["step"].(float64)
		row := v.cases[id]
		steps := arr(row["test_steps"])
		if !v.links[id][point] || step < 1 || step > float64(len(steps)) || step != float64(int(step)) {
			return fmt.Sprintf("evidence[%d]: check caseId, sourcePoints and 1-based step", i)
		}
		n := int(step) - 1
		key := pair{id, n}
		ids := arr(row["stepIds"])
		if seen[key] || !only(link, "caseId", "step", "action", "expected", "stepId", "reviewReason") ||
			has(link, "reviewReason") && (status != "needs_review" || strings.TrimSpace(str(link["reviewReason"])) == "") ||
			has(link, "stepId") && (n >= len(ids) || link["stepId"] != ids[n]) ||
			str(link["action"]) != str(steps[n]) || str(link["expected"]) != str(arr(row["expected_results"])[n]) ||
			strings.TrimSpace(str(link["action"])) == "" || strings.TrimSpace(str(link["expected"])) == "" {
			return fmt.Sprintf("evidence[%d]: verify unique step, stepId and exact action/expected text", i)
		}
		seen[key] = true
	}
	return ""
}
