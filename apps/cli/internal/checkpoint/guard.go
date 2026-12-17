package checkpoint

import (
	"encoding/json"
	"strings"
	"time"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/validation"
)

func stateError() (output.Result, int) {
	return output.Result{Code: 5, Message: "checkpoint busy or unavailable; check the private config directory and resume before retrying", Data: nil}, 5
}

func advice(msg string) string {
	switch {
	case strings.HasPrefix(msg, "schema:"):
		return "match the indicated path and rule in outputSchema"
	case strings.HasPrefix(msg, "source:cases"):
		return "link every frozen point using sourcePoints or verified pointRefs"
	case strings.HasPrefix(msg, "source_or_content:cases"), msg == "source:acceptanceEvidence":
		return "check history, exact frozen criteria and 1-based step evidence"
	case strings.HasPrefix(msg, "source_or_content:"):
		return "check the indicated field and references against frozen sources"
	case msg == "stage_active":
		return "wait for generation status to clear, then recheck the candidate"
	case msg == "stale_or_foreign_packet" || msg == "candidate_changed" || msg == "upstream_changed":
		return "stop and recheck sources and identity before preparing again"
	case msg == "attempt_content_changed":
		return "recover the original file; do not change a committed attempt"
	case msg == "check_exists" || msg == "answer_exists" || msg == "ask_user":
		return "read review get and resolve the open question before continuing"
	}
	return "check the current plan and schema; do not automatically retry"
}
func guarded(cmd string) bool {
	switch cmd {
	case "external.prepare", "review.prepare", "external.submit", "review.submit", "generation.run", "review.record":
		return true
	}
	return catalog.LocalParameters(cmd) != ""
}

// Guard serializes writes for one scope. Local resume and validate never call send.
func (c Scope) Guard(cmd, token string, flags map[string]string, body any, send func() (output.Result, int)) (output.Result, int) {
	if !guarded(cmd) {
		return send()
	}
	j, unlock, err := openJournal(c, token, cmd, flags)
	if err != nil {
		return stateError()
	}
	defer unlock()
	if strings.HasSuffix(cmd, ".resume") {
		if j.State == "" {
			return output.Result{Code: 5, Message: "no checkpoint for this identity and stage; check the plan", Data: nil}, 5
		}
		return output.Result{Code: 0, Message: "local checkpoint; confirm live state before continuing", Data: j.checkpoint}, 0
	}
	now := time.Now().Unix()
	if strings.HasSuffix(cmd, ".prepare") {
		if j.State == "uncertain" {
			return output.Result{Code: 5, Message: "unresolved write; resume and verify the original operation first", Data: j.checkpoint}, 5
		}
		r, status := send()
		if status != 0 {
			return r, status
		}
		data := obj(r.Data)
		rules, err := validation.Freeze(data)
		if err != nil {
			return output.Result{Code: 8, Message: "cannot freeze validation rules; check input packet", Data: nil}, 8
		}
		ticket := str(data["attemptId"])
		// Limit the number of retained packets in this stage.
		if len(j.Order) >= 16 {
			delete(j.Tickets, j.Order[0])
			j.Order = j.Order[1:]
		}
		j.Order = append(j.Order, ticket)
		j.Tickets[ticket] = rules
		j.State = "prepared"
		j.Operation = cmd
		j.Attempt = ticket
		j.RulesHash = str(data["rulesHash"])
		j.Candidate = ""
		j.Content = ""
		j.Tries = 0
		if j.save() != nil {
			return stateError()
		}
		return r, 0
	}
	hash := validation.Fingerprint(body)
	if strings.HasSuffix(cmd, ".submit") || strings.HasSuffix(cmd, ".validate") {
		ticket := flags["attempt"]
		rules, found := j.Tickets[ticket]
		if !found {
			return output.Result{Code: 5, Message: "missing local preparation for this identity, stage and attempt; check resume before preparing", Data: nil}, 5
		}
		raw := body.(map[string]string)["content"]
		hash = validation.Digest(raw)
		j.RulesHash = rules.Digest
		if issue := rules.Validate(raw); issue != "" {
			return output.Result{Code: 2, Message: "preflight: " + issue, Data: map[string]any{"sent": false, "attemptId": ticket}}, 2
		}
		if strings.HasSuffix(cmd, ".validate") {
			checks := map[string]any{"sent": false, "attemptId": ticket, "sha256": hash}
			if flags["stage"] == "case_names" {
				var out map[string]any
				_ = json.Unmarshal([]byte(raw), &out)
				if len(arr(out["acceptanceCriteria"])) == 0 {
					checks["warning"] = "acceptanceCriteria absent: downstream step evidence cannot be checked; include confirmed criteria for detailed_cases"
				}
			}
			return output.Result{Code: 0, Message: "local checks passed; server validation still required", Data: checks}, 0
		}
	}
	if j.Until > now {
		return output.Result{Code: 5, Message: "retry limit reached; inspect the checkpoint and wait until retryAfterUnix", Data: j.checkpoint}, 5
	}
	if j.Until != 0 {
		j.Until = 0
		j.Tries = 0
		j.Failures = 0
		j.Rejections = 0
	}
	same := j.Operation == cmd && j.Content == hash && (flags["attempt"] == "" || flags["attempt"] == j.Attempt)
	if j.State == "submitted" && !same && ((flags["attempt"] != "" && j.Attempt == flags["attempt"]) || (flags["request-id"] != "" && j.Request == flags["request-id"])) {
		return output.Result{Code: 5, Message: "already submitted; recover the saved receipt instead of changing the content", Data: j.checkpoint}, 5
	}
	if j.State == "uncertain" && !same {
		return output.Result{Code: 5, Message: "unresolved write; use the same operation, id and identical content", Data: j.checkpoint}, 5
	}
	if j.State == "rejected" && same {
		return output.Result{Code: 5, Message: "unchanged rejected input; " + advice(j.LastError), Data: j.checkpoint}, 5
	}
	if j.State != "uncertain" {
		j.Tries = 0
	}
	j.Tries++
	if cmd == "review.record" {
		var report map[string]any
		_ = json.Unmarshal([]byte(body.(map[string]string)["content"]), &report)
		j.Review = reviewDigests(report)
	}
	j.State = "uncertain"
	j.Operation = cmd
	j.Content = hash
	j.Attempt = flags["attempt"]
	j.Request = flags["request-id"]
	j.Candidate = ""
	if j.Tries >= 3 {
		j.Until = now + 600
	}
	if j.save() != nil {
		return stateError()
	}
	r, status := send()
	switch status {
	case 0:
		j.State = "submitted"
		j.LastError = ""
		j.Failures = 0
		j.Rejections = 0
		j.Until = 0
		data := obj(r.Data)
		if cmd == "generation.run" {
			j.Attempt = str(data["attemptId"])
		}
		j.Candidate = str(data["candidateId"])
	case 6, 8:
		// The write-ahead record already requires an identical replay after a lost response.
		return r, status
	default:
		j.State = "blocked"
		j.Until = 0
		if status == 5 && (r.Code == 400 || r.Code == 409) && output.IsRejection(r.Message) {
			if r.Message != "stage_active" {
				j.State = "rejected"
				if j.LastError != r.Message {
					j.Failures = 0
				}
				j.Failures++
				j.Rejections++
				if j.Failures >= 2 || j.Rejections >= 3 {
					j.Until = now + 600
				}
			}
			r.Data = map[string]any{"hint": advice(r.Message), "retryAfterUnix": j.Until}
		}
		j.LastError = r.Message
	}
	if err := j.save(); err != nil {
		return output.Result{Code: 6, Message: "checkpoint update failed after request; resume and check server before retrying", Data: nil}, 6
	}
	return r, status
}

func obj(v any) map[string]any { m, _ := v.(map[string]any); return m }
func arr(v any) []any          { a, _ := v.([]any); return a }
func str(v any) string         { s, _ := v.(string); return s }
