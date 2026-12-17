package services

import (
	"os"
	"path/filepath"
	"testing"

	"mtx.local/cli/internal/catalog"
)

func TestPreparedCreationKeepsOriginalTargetAndContent(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "draft.json")
	const draft = `{"name":"First"}`
	if err = os.WriteFile(file, []byte(draft), 0600); err != nil {
		t.Fatal(err)
	}
	flags := map[string]string{"file": file, "sprint": "S", "request-id": "12345678-1234-1234-1234-123456789abc"}
	req, fail := Prepare(c, "requirement.preview", flags)
	if fail != nil {
		t.Fatal(fail)
	}
	flags["sprint"] = "different"
	if err = os.WriteFile(file, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if req.path != "/v1/agent/sprints/S/requirements/preview" || req.flags["sprint"] != "S" || req.body.(map[string]string)["content"] != draft {
		t.Fatal("prepared request changed")
	}
}

func TestUnimplementedWriteCannotFallBackToRead(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	c.Commands["future.write"] = c.Commands["generation.cancel"]
	if req, fail := Prepare(c, "future.write", map[string]string{"attempt": "A"}); req != nil || fail == nil || fail.Code != 8 {
		t.Fatalf("unexpected result %v %v", req, fail)
	}
}
