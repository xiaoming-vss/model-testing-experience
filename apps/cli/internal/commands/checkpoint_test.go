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
	"mtx.local/cli/internal/checkpoint"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/validation"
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

func seedPreparation(t *testing.T, site, token, cmd, attempt string, flags map[string]string) {
	t.Helper()
	scope := checkpoint.Scope{Site: site}
	r, code := scope.Guard(cmd, token, flags, nil, func() (output.Result, int) {
		return output.Result{Code: 0, Message: "ok", Data: map[string]any{"attemptId": attempt, "outputSchema": `{"type":"object"}`, "inputs": "{}"}}, 0
	})
	if code != 0 {
		t.Fatal(r)
	}
}
func TestCheckpointAcrossCalls(t *testing.T) {
	const ticket = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	const secret = "mtx_pat_unit"
	schema := `{"type":"object","properties":{"testPoints":{"type":"array","minItems":1}},"required":["testPoints"],"additionalProperties":false}`
	packet := map[string]any{"requirementId": "R", "stage": "case_names", "attemptId": ticket, "instructions": "private prompt", "outputSchema": schema, "inputs": `{"material":{"text":"private material"}}`, "skill": "s", "rulesHash": validation.RulesDigest("s", "private prompt", schema)}
	posts := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			json.NewEncoder(w).Encode(output.Result{Code: 0, Message: "ok", Data: packet})
			return
		}
		posts++
		if posts == 1 {
			w.WriteHeader(503)
			io.WriteString(w, `{"code":503,"message":"private material"}`)
			return
		}
		json.NewEncoder(w).Encode(output.Result{Code: 0, Message: "ok", Data: map[string]any{"candidateId": "C", "attemptId": ticket, "replayed": true}})
	}))
	defer server.Close()
	c, _ := catalog.Load()
	file := filepath.Join(t.TempDir(), "input.json")
	write := func(raw string) {
		t.Helper()
		if err := os.WriteFile(file, []byte(raw), 0600); err != nil {
			t.Fatal(err)
		}
	}
	call := func(sub, token string, want int) map[string]any {
		t.Helper()
		args := []string{"external", sub, "--site", server.URL, "--pat-stdin", "--requirement", "R", "--stage", "case_names"}
		if sub == "validate" || sub == "submit" {
			args = append(args, "--attempt", ticket, "--file", file)
		}
		r, code := Online(c, args, strings.NewReader(token), io.Discard)
		if code != want {
			t.Fatalf("%s: %d %v", sub, code, r)
		}
		b, _ := json.Marshal(r.Data)
		var v map[string]any
		json.Unmarshal(b, &v)
		return v
	}
	call("prepare", secret, 0)
	call("resume", "mtx_pat_other", 5)
	write(`{"testPoints":[]}`)
	call("submit", secret, 2)
	write(`{"testPoints":[{"id":"P1","name":"private output"}]}`)
	call("validate", secret, 0)
	if posts != 0 {
		t.Fatal("preflight reached server")
	}
	call("submit", secret, 6)
	if call("resume", secret, 0)["state"] != "uncertain" {
		t.Fatal("lost intent")
	}
	call("prepare", secret, 5)
	write(`{"testPoints":[{"id":"P1","name":"changed"}]}`)
	call("submit", secret, 5)
	write(`{"testPoints":[{"id":"P1","name":"private output"}]}`)
	call("submit", secret, 0)
	if call("resume", secret, 0)["candidateId"] != "C" || posts != 2 {
		t.Fatal("lost receipt")
	}
	dir, _ := os.UserConfigDir()
	paths, _ := filepath.Glob(filepath.Join(dir, "mtx", "checkpoints-v1", "*.json"))
	if len(paths) == 0 {
		t.Fatal("missing state")
	}
	for _, path := range paths {
		raw, _ := os.ReadFile(path)
		if strings.Contains(string(raw), secret) || strings.Contains(string(raw), "private ") {
			t.Fatal("secret or payload in state")
		}
	}
}
