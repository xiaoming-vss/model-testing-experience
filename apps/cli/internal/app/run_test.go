package app

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func execute(t *testing.T, status int, args ...string) string {
	t.Helper()
	var out, diagnostic bytes.Buffer
	if got := Run(args, strings.NewReader(""), &out, &diagnostic); got != status || diagnostic.Len() != 0 {
		t.Fatalf("%v: status %d, out %s, diagnostic %s", args, got, out.String(), diagnostic.String())
	}
	return out.String()
}

func TestDiscovery(t *testing.T) {
	if !strings.Contains(execute(t, 0, "--help"), "offline") {
		t.Fatal("missing offline notice")
	}
	var versionInfo struct {
		Version         string
		ContractVersion int
		Offline         bool
	}
	if err := json.Unmarshal([]byte(execute(t, 0, "version")), &versionInfo); err != nil || versionInfo.Version == "" || versionInfo.ContractVersion != 1 || versionInfo.Offline {
		t.Fatalf("invalid version: %+v %v", versionInfo, err)
	}
	var names []string
	if err := json.Unmarshal([]byte(execute(t, 0, "schema")), &names); err != nil || len(names) != 27 {
		t.Fatalf("inventory: %v %v", names, err)
	}
	for _, name := range names {
		method := "GET"
		if strings.HasSuffix(name, ".create") || strings.HasSuffix(name, ".preview") || name == "generation.run" || name == "generation.cancel" || name == "external.submit" || name == "review.submit" || name == "review.record" {
			method = "POST"
		}
		var op struct {
			Path, Method string
			Available    bool
		}
		if err := json.Unmarshal([]byte(execute(t, 0, "schema", name)), &op); err != nil || !op.Available || !strings.HasPrefix(op.Path, "/v1/agent/") || op.Method != method {
			t.Fatalf("invalid schema: %s %+v %v", name, op, err)
		}
		execute(t, 2, strings.Split(name, ".")...)
	}
}

func TestErrorsDoNotEchoInput(t *testing.T) {
	for _, args := range [][]string{{"unknown"}, {"schema", "invalid"}, {"version", "extra"}, {"schema", "--all", "extra"}} {
		raw := execute(t, 2, args...)
		var result struct{ Code int }
		if err := json.Unmarshal([]byte(raw), &result); err != nil || result.Code != 2 || strings.Contains(raw, "invalid") || strings.Contains(raw, "extra") {
			t.Errorf("unexpected error response: %s", raw)
		}
	}
}

func TestOfflineCommandHelp(t *testing.T) {
	var names []string
	if err := json.Unmarshal([]byte(execute(t, 0, "schema")), &names); err != nil {
		t.Fatal(err)
	}
	for _, name := range names {
		want := execute(t, 0, "schema", name)
		if got := execute(t, 0, append(strings.Split(name, "."), "--help")...); got != want {
			t.Fatal(name)
		}
	}
}

func TestSkillInventoryMatchesInstallations(t *testing.T) {
	var inventory struct {
		Data struct {
			Items   []struct{ Name, Description, SHA256 string }
			Default string
		}
	}
	if err := json.Unmarshal([]byte(execute(t, 0, "skill", "list")), &inventory); err != nil {
		t.Fatal(err)
	}
	if len(inventory.Data.Items) != 3 || inventory.Data.Default != "mtx-case-lookup" {
		t.Fatal(inventory)
	}
	for _, agent := range []string{"codex", "claude-code", "zcode"} {
		t.Setenv("HOME", t.TempDir())
		t.Setenv("CODEX_HOME", t.TempDir())
		for _, item := range inventory.Data.Items {
			execute(t, 0, "skill", "install", "--agent", agent, "--name", item.Name)
			raw := execute(t, 0, "skill", "verify", "--agent", agent, "--name", item.Name)
			if item.Description == "" || len(item.SHA256) != 64 || !strings.Contains(raw, item.SHA256) {
				t.Fatal(item)
			}
		}
	}
}
func TestLocalSchemaMatchesFlags(t *testing.T) {
	for _, name := range []string{"external.resume", "review.resume", "generation.resume", "external.validate", "review.validate"} {
		var shape struct {
			Local   bool
			Request struct{ Required []string }
		}
		b := execute(t, 0, "schema", name)
		if json.Unmarshal([]byte(b), &shape) != nil || !shape.Local || len(shape.Request.Required) == 0 {
			t.Fatal(name)
		}
		if execute(t, 0, append(strings.Split(name, "."), "--help")...) != b {
			t.Fatal(name)
		}
	}
}
