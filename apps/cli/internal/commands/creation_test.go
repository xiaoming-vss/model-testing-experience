package commands

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/output"
)

func TestCreationPreviewRequiredAndBound(t *testing.T) {
	catalog, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	id := "12345678-1234-1234-1234-123456789abc"
	token := strings.Repeat("b", 64)
	payload := `{"name":"order"}`
	path := filepath.Join(t.TempDir(), "draft.json")
	if err := os.WriteFile(path, []byte(payload), 0600); err != nil {
		t.Fatal(err)
	}
	calls := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		var b map[string]string
		if r.Method != "POST" || json.NewDecoder(r.Body).Decode(&b) != nil || b["content"] != payload || b["requestId"] != id {
			t.Error("incorrect input")
		}
		switch r.URL.Path {
		case "/v1/agent/sprints/S/requirements/preview":
			if len(b) != 2 {
				t.Error("preview fields")
			}
			json.NewEncoder(w).Encode(output.Result{Code: 0, Message: "ok", Data: map[string]any{"projectId": "P", "parentId": "S", "requestId": id, "previewToken": token, "name": "order", "summary": "no document"}})
		case "/v1/agent/sprints/S/requirements":
			if b["previewToken"] != token {
				t.Error("preview token mismatch")
			}
			json.NewEncoder(w).Encode(output.Result{Code: 0, Message: "ok", Data: map[string]any{"projectId": "P", "sprintId": "S", "requestId": id, "requirementId": "R", "replayed": false}})
		default:
			t.Error("wrong route")
		}
	}))
	defer server.Close()
	run := func(action string, want int, options ...string) {
		a := []string{"requirement", action, "--site", server.URL, "--pat-stdin", "--sprint", "S", "--file", path, "--request-id", id}
		reply, code := Online(catalog, append(a, options...), strings.NewReader("mtx_pat_unit"), io.Discard)
		if code != want {
			t.Fatalf("%s: %v %d", action, reply, code)
		}
	}
	run("create", 2)
	run("preview", 0)
	run("create", 0, "--preview", token)
	if calls != 2 {
		t.Fatal("unexpected write")
	}
}
