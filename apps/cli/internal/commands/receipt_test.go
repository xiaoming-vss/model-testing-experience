package commands

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/validation"
)

func TestRejectUnrelatedResponses(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "payload.json")
	if err := os.WriteFile(file, []byte(pointDraft), 0600); err != nil {
		t.Fatal(err)
	}
	attempt := strings.Repeat("a", 64)
	const id = "12345678-1234-1234-1234-123456789abc"
	const progress = `{"attemptId":"other","requirementId":"R","kind":"function","stage":"case_names","status":"success","completedModules":1,"totalModules":1,"candidateId":"foreign","failureReason":null}`
	const review = " --requirement R --stage case_names --candidate C --snapshot S"
	for _, tc := range []struct{ command, body, hint string }{
		{"generation wait --attempt A", progress, ""},
		{"generation progress --attempt A", progress, ""},
		{"generation cancel --attempt A", progress, "generation progress"},
		{"generation run --requirement R --kind function --stage case_names --connection L --request-id " + id, `{"attemptId":"foreign","requestId":"other","replayed":false}`, "request-id"},
		{"review record" + review + " --file " + file, `{"candidateId":"C","snapshotId":"other","parentId":null,"childId":null,"round":0,"state":"ready","answers":[],"questions":[],"summary":"foreign","suggestion":null}`, "review get"},
		{"review submit" + review + " --file " + file + " --attempt " + attempt, `{"attemptId":"` + strings.Repeat("b", 64) + `","candidateId":"foreign","replayed":false}`, "same attempt"},
		{"generation graph --requirement R", `{"requirementId":"foreign","stages":[]}`, ""},
		{"sprint list --project P", `{"items":[{"sprintId":"S","projectId":"foreign","name":"N","status":"running"}],"total":1}`, ""},
	} {
		t.Run(strings.Join(strings.Fields(tc.command)[:2], "_"), func(t *testing.T) {
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				fmt.Fprintf(w, `{"code":0,"message":"ok","data":%s}`, tc.body)
			}))
			defer srv.Close()
			if strings.HasPrefix(tc.command, "review submit") {
				seedPreparation(t, srv.URL, "mtx_pat_test", "review.prepare", attempt, map[string]string{"requirement": "R", "stage": "case_names", "candidate": "C", "snapshot": "S"})
			}
			args := append(strings.Fields(tc.command), "--site", srv.URL, "--pat-stdin")
			r, status := Online(c, args, strings.NewReader("mtx_pat_test"), io.Discard)
			if status != 8 || !strings.Contains(r.Message, tc.hint) || strings.Contains(fmt.Sprint(r.Data), "foreign") {
				t.Errorf("unexpected result: %d %+v", status, r)
			}
		})
	}
}

func TestRevisionReturnsChildAndBindsAttempt(t *testing.T) {
	flags := map[string]string{"candidate": "parent", "attempt": "A"}
	for _, id := range []string{"child", "parent"} {
		if validation.BoundResponse("review.submit", flags, map[string]any{"attemptId": "A", "candidateId": id}) != (id == "child") {
			t.Fatal(id)
		}
	}
}
func TestMissingBusinessCodeIsNotSuccess(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"message":"ok","data":{"items":[],"total":0}}`)
	}))
	defer srv.Close()
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	_, status := Online(c, []string{"project", "list", "--site", srv.URL, "--pat-stdin"}, strings.NewReader("mtx_pat_example"), io.Discard)
	if status != 8 {
		t.Fatal(status)
	}
}

func TestRecoveryIdentifiersCannotBeEmpty(t *testing.T) {
	if validation.Matches(catalog.Shape{Type: "string", MinLength: 1}, "") {
		t.Fatal("empty required id")
	}
	if !validation.Matches(catalog.Shape{Type: "string"}, "") {
		t.Fatal("valid empty text rejected")
	}
}

func TestRecordingUncertainDoesNotEchoFile(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "report.json")
	if err := os.WriteFile(file, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(503)
		io.WriteString(w, `{"code":503,"message":"private","data":null}`)
	}))
	defer srv.Close()
	args := []string{"review", "record", "--requirement", "R", "--stage", "case_names", "--candidate", "C", "--snapshot", "S", "--file", file, "--site", srv.URL, "--pat-stdin"}
	reply, code := Online(c, args, strings.NewReader("mtx_pat_test"), io.Discard)
	if code != 6 || !strings.Contains(reply.Message, "review get") || strings.Contains(reply.Message, "private") || reply.Data != nil {
		t.Fatal(reply)
	}
	for _, raw := range []string{"null", "[]", "true", "42"} {
		if err := os.WriteFile(file, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
		if _, ok := validation.ArtifactFile(file, 256<<10); ok {
			t.Fatal("non-object artifact accepted")
		}
	}
}
