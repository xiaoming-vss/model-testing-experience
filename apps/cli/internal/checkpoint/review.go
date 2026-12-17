package checkpoint

import (
	"slices"
	"strings"

	"mtx.local/cli/internal/validation"
)

// Compare only the fields in the original write. The service trims review text.
func reviewDigests(report map[string]any) []string {
	normalize := func(row map[string]any) string {
		v := map[string]any{}
		for k, x := range row {
			if s, ok := x.(string); ok {
				v[k] = strings.TrimSpace(s)
			} else {
				v[k] = x
			}
		}
		return validation.Fingerprint(v)
	}
	if answers, ok := report["answers"].([]any); ok {
		keys := []string{}
		for _, a := range answers {
			keys = append(keys, normalize(obj(a)))
		}
		return keys
	}
	qs := []string{}
	for _, q := range arr(report["questions"]) {
		qs = append(qs, normalize(obj(q)))
	}
	return []string{normalize(map[string]any{"summary": report["summary"], "suggestion": report["suggestion"], "questions": qs})}
}

func (c Scope) ReconcileReview(token string, flags map[string]string, view map[string]any) {
	j, unlock, err := openJournal(c, token, "review.get", flags)
	if err != nil {
		return
	}
	defer unlock()
	if j.State != "uncertain" || j.Operation != "review.record" || len(j.Review) == 0 || view["state"] == "unchecked" {
		return
	}
	saved := reviewDigests(view)
	report := map[string]any{"summary": view["summary"], "suggestion": view["suggestion"], "questions": view["questions"]}
	saved = append(saved, reviewDigests(report)...)
	for _, wanted := range j.Review {
		if !slices.Contains(saved, wanted) {
			return
		}
	}
	j.State = "submitted"
	j.Until = 0
	j.Candidate = flags["candidate"]
	j.Failures = 0
	j.Rejections = 0
	j.LastError = ""
	// A read is still valid if caching fails. The write guard stays closed on disk.
	_ = j.save()
}
