package validation

import (
	"fmt"
	"slices"
	"strings"
)

type coverage struct {
	cases                              map[string]map[string]any
	links                              map[string]ids
	historical                         map[string]ids
	covered, pending, deferred, active ids
}

func (c Constraints) validateCases(out map[string]any) string {
	if c.History && arr(out["historicalCaseFindings"]) == nil {
		return "historicalCaseFindings: include an array, even when empty"
	}
	v := coverage{cases: map[string]map[string]any{}, links: map[string]ids{}, historical: map[string]ids{}, covered: ids{}, pending: ids{}, deferred: ids{}, active: ids{}}
	add := func(id string, refs []any) bool {
		if strings.TrimSpace(id) == "" || v.links[id] != nil {
			return false
		}
		v.links[id] = ids{}
		for _, item := range refs {
			ref := obj(item)
			if ref["stage"] != "case_names" {
				continue
			}
			p := Fingerprint(ref["pointId"])
			if _, ok := c.Points[p]; !ok {
				return false
			}
			v.links[id][p] = true
			v.covered[p] = true
		}
		return true
	}
	for i, val := range arr(out["cases"]) {
		row := obj(val)
		id := str(row["case_id"])
		if !add(id, arr(row["sourcePoints"])) || len(v.links[id]) == 0 || strings.ContainsAny(id, " \t\r\n") {
			return fmt.Sprintf("cases[%d]: check unique case_id and sourcePoints", i)
		}
		n := len(arr(row["test_steps"]))
		if n == 0 || len(arr(row["expected_results"])) != n || row["stepIds"] != nil && len(arr(row["stepIds"])) != n {
			return fmt.Sprintf("cases[%d]: pair every step with one result and optional step ID", i)
		}
		v.cases[id] = row
	}
	for _, val := range arr(out["historicalCaseFindings"]) {
		row := obj(val)
		if row["decision"] != "reuse" && row["decision"] != "modify" {
			continue
		}
		id := str(row["caseId"])
		if !add(id, arr(row["pointRefs"])) {
			return "historicalCaseFindings: check caseId and pointRefs"
		}
		v.historical[id] = ids{}
		for _, a := range arr(row["coveredAssertionIds"]) {
			key := Fingerprint(a)
			if !v.links[id][c.Assertions[key].Point] {
				return "historicalCaseFindings: coveredAssertionIds must belong to pointRefs"
			}
			v.historical[id][key] = true
		}
	}
	if issue := c.checkPending(out, v); issue != "" {
		return issue
	}
	rows := arr(out["assertionEvidence"])
	if rows == nil || len(rows) != len(c.Assertions) {
		return "assertionEvidence: include every frozen assertion exactly once"
	}
	seen := ids{}
	for i, item := range rows {
		row := obj(item)
		key := Fingerprint(row["assertionId"])
		if seen[key] {
			return fmt.Sprintf("assertionEvidence[%d]: duplicate assertionId", i)
		}
		seen[key] = true
		if issue := c.checkEvidence(row, v); issue != "" {
			return fmt.Sprintf("assertionEvidence[%d]: %s", i, issue)
		}
	}
	for key, point := range c.Points {
		if v.covered[key] {
			if !point.Confirmed && allPending(point.Blocks, c.Pending) {
				return "sourcePoints: unconfirmed-only point"
			}
			continue
		}
		if v.active[key] || !v.deferred[key] && !point.AllExcluded && slices.ContainsFunc(point.Blocks, func(b string) bool { return !v.pending[b] }) {
			return "source:cases.sourcePoints: missing frozen point"
		}
	}
	return ""
}

func allPending(blocks []string, pending map[string]string) bool {
	for _, b := range blocks {
		if pending[b] == "" {
			return false
		}
	}
	return len(blocks) > 0
}

func (c Constraints) checkPending(out map[string]any, v coverage) string {
	for _, val := range arr(out["pendingConfirmations"]) {
		row := obj(val)
		key := Fingerprint(row["blockId"])
		if v.pending[key] || c.Pending[key] != Fingerprint(row["items"]) {
			return "pendingConfirmations: preserve unconfirmed block items"
		}
		v.pending[key] = true
	}
	for _, val := range arr(out["pendingTestPoints"]) {
		row := obj(val)
		key := Fingerprint(row["pointId"])
		p, ok := c.Points[key]
		if !ok || p.Confirmed || v.deferred[key] || len(v.covered) == 0 || v.covered[key] || p.Title != Fingerprint(row["title"]) || p.ActiveIDs != Fingerprint(row["assertionIds"]) ||
			(row["origin"] != "generation" && row["origin"] != "review") || strings.TrimSpace(str(row["reason"])) == "" {
			return "pendingTestPoints: check frozen title, assertion IDs, reason, origin and coverage"
		}
		v.deferred[key] = true
	}
	return ""
}
