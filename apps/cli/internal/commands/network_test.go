package commands

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
)

func TestQueryAndProjection(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer mtx_pat_example" || r.URL.Path != "/v1/agent/projects/P/function-test-cases" || r.URL.Query().Get("invalidated") != "false" {
			t.Error("bad binding")
		}
		switch r.URL.Query().Get("page") {
		case "2":
			http.Error(w, "sensitive raw error", 500)
		case "3":
			io.WriteString(w, `{"code":0,"message":"ok","data":{"items":[],"total":1,"private":"secret"}}`)
		case "4":
			http.Redirect(w, r, "https://example.invalid", 302)
		default:
			io.WriteString(w, `{"code":0,"message":"ok","data":{"items":[],"total":0}}`)
		}
	}))
	defer server.Close()
	for page, want := range map[string]int{"1": 0, "2": 8, "3": 8, "4": 8, "0": 2} {
		r, code := Online(c, []string{"case", "list", "--site", server.URL, "--project", "P", "--pat-stdin", "--page", page, "--invalidated", "false"}, strings.NewReader("mtx_pat_example"), io.Discard)
		if code != want || (want != 0 && r.Data != nil) {
			t.Fatalf("page %s code %d", page, code)
		}
	}
}
func TestGenerationCommands(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	const root = "/v1/agent/requirements/R/generation"
	const stage = root + "/function/stages/case_names"
	const node = `"kind":"function","stage":"case_names","label":"测试点","state":"draft","configured":true,"requiredStages":["requirement_analysis"],"optionalStages":[],"continuationStage":"detailed_cases","activeRunId":null`
	const item = `"candidateId":"C","snapshotId":"V","isCurrent":false,"generationMode":"trial","disposition":"available","createdAt":"2026-12-15T12:00:00Z"`
	responses := map[string]string{
		root:                             `{"requirementId":"R","stages":[{` + node + `}]}`,
		stage:                            `{"requirementId":"R","currentCandidateId":null,` + node + `}`,
		stage + "/candidates?pageSize=1": `{"items":[{` + item + `}],"total":1}`,
		stage + "/candidates/C":          `{` + item + `,"requirementId":"R","kind":"function","stage":"case_names","content":"{}","format":"json","basisSources":[]}`,
		stage + "/candidates/private":    `{"items":[],"candidateToken":"private"}`,
	}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		value, ok := responses[r.URL.RequestURI()]
		if !ok || r.Method != "GET" {
			t.Errorf("unexpected operation %s %s", r.Method, r.URL.RequestURI())
			return
		}
		io.WriteString(w, `{"code":0,"message":"ok","data":`+value+`}`)
	}))
	defer server.Close()
	for command, want := range map[string]int{
		"generation graph --requirement R":                                                     0,
		"generation status --requirement R --kind function --stage case_names":                 0,
		"candidate list --requirement R --kind function --stage case_names --page-size 1":      0,
		"candidate get --requirement R --kind function --stage case_names --candidate C":       0,
		"candidate get --requirement R --kind function --stage case_names --candidate private": 8,
		"candidate get --requirement R --kind function --stage case_names":                     2,
		"candidate list --requirement R --kind function --stage case_names --page-size 101":    2,
		"generation status --requirement R --kind function --stage ../private":                 2,
	} {
		args := append(strings.Fields(command), "--site", server.URL, "--pat-stdin")
		r, got := Online(c, args, strings.NewReader("mtx_pat_example"), io.Discard)
		if want != got || (want != 0 && r.Data != nil) {
			t.Errorf("%s status %d, expected %d", command, got, want)
		}
	}
}

func TestPlatformGeneration(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	const id = "12345678-1234-1234-1234-123456789abc"
	const run = "generation run --requirement R --kind function --stage case_names --connection L --request-id "
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		switch r.Method + " " + r.URL.RequestURI() {
		case "POST /v1/agent/requirements/R/generation/function/stages/case_names/runs":
			if string(body) != `{"connectionId":"L","requestId":"`+id+`"}` {
				t.Error("unexpected request")
			}
			io.WriteString(w, `{"code":0,"message":"ok","data":{"attemptId":"A","requestId":"`+id+`","replayed":false}}`)
			return
		case "POST /v1/agent/generation/runs/A/cancel":
			if string(body) != "{}" {
				t.Error("cancel must send empty object")
			}
		case "GET /v1/agent/generation/runs/A", "GET /v1/agent/generation/runs/B":
		default:
			t.Errorf("unexpected request %s %s", r.Method, r.URL.RequestURI())
		}
		attempt := "A"
		status := "canceled"
		if strings.HasSuffix(r.URL.Path, "/B") {
			attempt = "B"
			status = "pending"
		}
		io.WriteString(w, `{"code":0,"message":"ok","data":{"attemptId":"`+attempt+`","requirementId":"R","kind":"function","stage":"case_names","status":"`+status+`","completedModules":0,"totalModules":0,"candidateId":null,"failureReason":null}}`)
	}))
	defer server.Close()
	for command, want := range map[string]int{
		run + id: 0, run + "bad": 2, run + id + " --config raw": 2,
		"generation cancel --attempt A":                 0,
		"generation cancel --attempt A --grant foreign": 2,
		"generation wait --attempt A":                   5,
		"generation wait --attempt B --timeout 1":       6,
		"generation wait --attempt A --timeout 3601":    2,
		"generation progress --attempt A --timeout 1":   2,
	} {
		args := append(strings.Fields(command), "--site", server.URL, "--pat-stdin")
		reply, got := Online(c, args, strings.NewReader("mtx_pat_example"), io.Discard)
		if got != want || (want == 6 && reply.Data == nil) {
			t.Errorf("%s: got %d, want %d", command, got, want)
		}
	}
}

func TestGoalPlanIsReadOnly(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.RequestURI() != "/v1/agent/requirements/R/generation/plans/case_names?regenerate=true" {
			t.Error("unexpected goal request")
		}
		io.WriteString(w, `{"code":0,"message":"ok","data":{"requirementId":"R","goal":"case_names","regenerate":true,"nextStage":"case_names","steps":[{"kind":"function","stage":"case_names","action":"generate","currentCandidateId":null,"activeAttemptId":null,"availableCount":0,"optionalStages":[]}]}}`)
	}))
	defer srv.Close()
	for suffix, want := range map[string]int{"--goal case_names --regenerate true": 0, "--goal import": 2, "--goal case_names --regenerate maybe": 2, "--goal case_names --adopt true": 2, "": 2} {
		args := append([]string{"generation", "plan", "--site", srv.URL, "--pat-stdin", "--requirement", "R"}, strings.Fields(suffix)...)
		_, got := Online(c, args, strings.NewReader("mtx_pat_test"), io.Discard)
		if got != want {
			t.Errorf("%q returned %d, expected %d", suffix, got, want)
		}
	}
}

func TestExternalAttemptRejectedBeforeReadingPAT(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	for _, op := range []string{"wait", "progress", "cancel"} {
		in := strings.NewReader("invalid")
		args := []string{"generation", op, "--attempt", strings.Repeat("a", 64), "--site", "https://example.org", "--pat-stdin"}
		if _, status := Online(c, args, in, io.Discard); status != 2 || in.Len() != len("invalid") {
			t.Fatalf("%s status=%d remaining=%d", op, status, in.Len())
		}
	}
}
