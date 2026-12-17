package commands

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/validation"
)

func TestExternalSubmission(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	attempt := strings.Repeat("a", 64)
	path := filepath.Join(t.TempDir(), "points output.json")
	const data = "{\"testPoints\":[]}\n"
	if err := os.WriteFile(path, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.RequestURI() != "/v1/agent/requirements/R/generation/function/stages/case_names/external" {
			t.Error("unexpected route")
		}
		var body map[string]string
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body) != 2 || body["content"] != data || body["attemptId"] != attempt {
			t.Error("invalid artifact")
		}
		w.WriteHeader(400)
		io.WriteString(w, `{"code":400,"message":"schema:testPoints:minItems","data":null}`)
	}))
	defer srv.Close()
	seedPreparation(t, srv.URL, "mtx_pat_test", "external.prepare", attempt, map[string]string{"requirement": "R", "stage": "case_names"})
	args := []string{"external", "submit", "--site", srv.URL, "--pat-stdin", "--requirement", "R", "--stage", "case_names", "--attempt", attempt, "--file", path}
	res, status := Online(c, args, strings.NewReader("mtx_pat_test"), io.Discard)
	if status != 5 || res.Message != "schema:testPoints:minItems" {
		t.Fatalf("invalid diagnostic %d %s", status, res.Message)
	}
	for _, bad := range []string{"", path + ".missing", filepath.Dir(path)} {
		if _, ok := validation.ExternalBody(attempt, bad); ok {
			t.Fatal("accepted invalid file")
		}
	}
	if _, ok := validation.ExternalBody("bad", path); ok {
		t.Fatal("accepted invalid ticket")
	}
	if err := os.WriteFile(path, []byte("not json"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, ok := validation.ExternalBody(attempt, path); ok {
		t.Fatal("accepted malformed JSON")
	}
}

func TestExternalPermissionOptIn(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	for _, opt := range []string{"", "--generation", "--platform-ai", "--external", "--review", "--create-sprint", "--create-requirement"} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			var body struct{ Operations []string }
			if r.URL.Path != "/v1/agent-auth/device" || json.NewDecoder(r.Body).Decode(&body) != nil {
				t.Error("invalid device request")
			}
			if slices.Contains(body.Operations, "sprint:create") != (opt == "--create-sprint") || slices.Contains(body.Operations, "requirement:create") != (opt == "--create-requirement") {
				t.Errorf("unexpected create permissions %q", opt)
			}
			if slices.Contains(body.Operations, "generation:self-check") != (opt == "--review") || slices.Contains(body.Operations, "generation:external") != (opt == "--external") || slices.Contains(body.Operations, "generation:run") != (opt == "--platform-ai") {
				t.Errorf("wrong permissions for %q", opt)
			}
			w.WriteHeader(400)
			io.WriteString(w, `{"code":400,"message":"stop","data":null}`)
		}))
		args := []string{"auth", "login", "--site", srv.URL, "--profile", "test"}
		if opt != "" {
			args = append(args, opt)
		}
		_, status := Online(c, args, strings.NewReader(""), io.Discard)
		srv.Close()
		if status != 5 {
			t.Errorf("unexpected status %d", status)
		}
	}
}
