package skills

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func TestInstallKeepsEdits(t *testing.T) {
	t.Setenv("CODEX_HOME", t.TempDir())
	path, err := Install("codex", Name)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = Install("codex", Name); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, []byte("local edits"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = Install("codex", Name); err == nil {
		t.Fatal("expected conflict")
	}
	data, err := os.ReadFile(path)
	if err != nil || string(data) != "local edits" {
		t.Fatal("edits lost")
	}
}

func TestReviewInstall(t *testing.T) {
	t.Setenv("CODEX_HOME", t.TempDir())
	path, err := Install("codex", Review)
	if err != nil {
		t.Fatal(err)
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != string(reviewContent) {
		t.Fatal("review skill mismatch")
	}
	if _, err := Install("codex", "../../untrusted"); err == nil {
		t.Fatal("unknown skill")
	}
}

func TestWorkflowIncludesCanonicalReview(t *testing.T) {
	for _, agent := range []string{"codex", "claude-code", "zcode"} {
		root := t.TempDir()
		t.Setenv("CODEX_HOME", root)
		t.Setenv("HOME", root)
		path, err := Install(agent, Workflow)
		if err != nil {
			t.Fatal(err)
		}
		data, err := os.ReadFile(path)
		if err != nil || filepath.Base(filepath.Dir(path)) != Workflow {
			t.Fatal("wrong workflow path")
		}
		_, procedure, _ := bytes.Cut(reviewContent, []byte("\n---\n"))
		if !bytes.HasPrefix(data, workflowContent) || !bytes.HasSuffix(data, procedure) || bytes.Count(data, []byte("name: mtx-")) != 1 {
			t.Fatal("incomplete workflow")
		}
		if _, err := Install(agent, Workflow); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte("user"), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := Install(agent, Workflow); err == nil {
			t.Fatal("overwrote user edits")
		}
	}
}

func TestVerifyDoesNotWrite(t *testing.T) {
	home := t.TempDir()
	t.Setenv("CODEX_HOME", home)
	if _, err := Verify("codex", Workflow); err == nil {
		t.Fatal("accepted absent skill")
	}
	if entries, _ := os.ReadDir(home); len(entries) != 0 {
		t.Fatal("changed home")
	}
	path, err := Install("codex", Workflow)
	if err != nil {
		t.Fatal(err)
	}
	hash, err := Verify("codex", Workflow)
	if err != nil || len(hash) != 64 {
		t.Fatal("unverified skill")
	}
	if err := os.WriteFile(path, []byte("user content"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := Verify("codex", Workflow); err == nil {
		t.Fatal("missed local edits")
	}
	if data, _ := os.ReadFile(path); string(data) != "user content" {
		t.Fatal("overwrote file")
	}
}

func TestZCodeUsesSeparateSkillDirectory(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("CODEX_HOME", t.TempDir())
	path, err := Install("zcode", Workflow)
	if err != nil {
		t.Fatal(err)
	}
	if path != filepath.Join(home, ".zcode", "skills", Workflow, "SKILL.md") {
		t.Fatal(path)
	}
	for _, agent := range []string{"claude-code", "codex"} {
		if _, err := Verify(agent, Workflow); err == nil {
			t.Fatalf("%s incorrectly detected ZCode installation", agent)
		}
	}
}
