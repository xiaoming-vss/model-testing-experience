package checkpoint

import (
	"encoding/json"
	"os"
	"testing"

	"mtx.local/cli/internal/output"
)

func TestMain(m *testing.M) {
	dir, err := os.MkdirTemp("", "mtx-test-*")
	if err != nil {
		panic(err)
	}
	os.Setenv("XDG_CONFIG_HOME", dir)
	os.Setenv("HOME", dir)
	os.Setenv("AppData", dir)
	code := m.Run()
	os.RemoveAll(dir)
	os.Exit(code)
}

type runInput struct{ Connection, RequestID string }

func TestRetryLimit(t *testing.T) {
	for _, status := range []int{5, 6} {
		c := Scope{Site: t.TempDir()}
		flags := map[string]string{"requirement": "R", "stage": "case_names", "candidate": "C", "snapshot": "S"}
		calls := 0
		send := func() (output.Result, int) {
			calls++
			return output.Result{Code: 400, Message: "invalid_review", Data: nil}, status
		}
		record := func(raw string) int {
			_, code := c.Guard("review.record", "tok", flags, map[string]string{"content": raw}, send)
			return code
		}
		record("{}")
		record("{}")
		if status == 5 {
			if calls != 1 {
				t.Fatal("unchanged input retried")
			}
			record(`{"summary":"a"}`)
			record(`{"summary":"b"}`)
			if calls != 2 {
				t.Fatal("unbounded validation retries")
			}
		} else {
			record("{}")
			if record("{}") != 5 || calls != 3 {
				t.Fatal("unbounded replays")
			}
		}
	}
}

func TestReviewReadBack(t *testing.T) {
	c := Scope{Site: t.TempDir()}
	f := map[string]string{"requirement": "R", "candidate": "C", "stage": "case_names", "snapshot": "S"}
	report := map[string]any{"summary": "result", "suggestion": nil, "questions": []any{}}
	b, _ := json.Marshal(report)
	c.Guard("review.record", "token", f, map[string]string{"content": string(b)}, func() (output.Result, int) { return output.Result{}, 6 })
	for _, summary := range []string{"different", "result"} {
		report["summary"] = summary
		report["state"] = "user_decision"
		report["answers"] = []any{}
		c.ReconcileReview("token", f, report)
		r, _ := c.Guard("review.resume", "token", f, nil, nil)
		if (r.Data.(checkpoint).State == "submitted") != (summary == "result") {
			t.Fatal("wrong reconciliation")
		}
	}
}

func TestAlternatingValidationErrorsHaveACeiling(t *testing.T) {
	c := Scope{Site: t.TempDir()}
	f := map[string]string{"requirement": "R", "stage": "case_names", "candidate": "C", "snapshot": "S"}
	calls := 0
	for _, msg := range []string{"unknown_question", "duplicate_question", "invalid_review", "answer_exists"} {
		r, status := c.Guard("review.record", "token", f, map[string]string{"content": msg}, func() (output.Result, int) {
			calls++
			return output.Result{Code: 400, Message: msg, Data: nil}, 5
		})
		if status != 5 {
			t.Fatal(r)
		}
	}
	if calls != 3 {
		t.Fatal(calls)
	}
	r, _ := c.Guard("review.resume", "token", f, nil, nil)
	if r.Data.(checkpoint).Until == 0 {
		t.Fatal("missing retry time")
	}
}

func TestDispatchRecoveryAndLock(t *testing.T) {
	c := Scope{Site: t.TempDir()}
	f := map[string]string{"kind": "function", "requirement": "R", "stage": "case_names", "request-id": "Q1"}
	lock, release, err := openJournal(c, "test", "generation.run", f)
	if err != nil || lock == nil {
		t.Fatal(err)
	}
	if _, status := c.Guard("generation.run", "test", f, runInput{}, nil); status != 5 {
		t.Fatal("concurrent writer admitted")
	}
	release()
	body := runInput{Connection: "L", RequestID: "Q1"}
	c.Guard("generation.run", "test", f, body, func() (output.Result, int) { return output.Result{}, 6 })
	r, status := c.Guard("generation.resume", "test", f, nil, nil)
	if status != 0 || r.Data.(checkpoint).Request != "Q1" {
		t.Fatal("lost request")
	}
	body.RequestID = "Q2"
	f["request-id"] = "Q2"
	if _, status = c.Guard("generation.run", "test", f, body, nil); status != 5 {
		t.Fatal("duplicate dispatch")
	}
	f["request-id"] = "Q1"
	body.RequestID = "Q1"
	c.Guard("generation.run", "test", f, body, func() (output.Result, int) {
		return output.Result{Code: 0, Message: "ok", Data: map[string]any{"attemptId": "A"}}, 0
	})
	r, status = c.Guard("generation.resume", "test", f, nil, nil)
	if status != 0 || r.Data.(checkpoint).Attempt != "A" {
		t.Fatal(r)
	}
}
