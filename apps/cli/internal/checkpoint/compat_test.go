package checkpoint

import (
	"os"
	"path/filepath"
	"testing"
)

func TestResumeV1File(t *testing.T) {
	base, err := os.UserConfigDir()
	if err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(base, "mtx", "checkpoints-v1")
	if err = os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	// Fixed v1 filename and fields catch accidental changes to the scope digest or encoding.
	file := filepath.Join(dir, "eaf439f33959b243efa6a26f9eedea44d3168bdbef983a58f0c5bdf45b1bbad5.json")
	data := `{"state":"uncertain","requestId":"Q1","tries":1,"operation":"generation.run"}`
	if err = os.WriteFile(file, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	scope := Scope{Site: "https://example.invalid"}
	flags := map[string]string{"kind": "function", "stage": "case_names", "requirement": "R"}
	r, status := scope.Guard("generation.resume", "mtx_pat_fixture", flags, nil, nil)
	if status != 0 || r.Data.(checkpoint).Request != "Q1" || r.Data.(checkpoint).State != "uncertain" {
		t.Fatal("lost v1 checkpoint", r)
	}
	if _, status = scope.Guard("generation.resume", "mtx_pat_other", flags, nil, nil); status != 5 {
		t.Fatal("checkpoint leaked between credentials")
	}
}
