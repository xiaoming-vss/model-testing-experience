package checkpoint

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"

	"mtx.local/cli/internal/validation"
)

type Scope struct{ Site, Profile string }
type checkpoint struct {
	State      string `json:"state"`
	Attempt    string `json:"attemptId,omitempty"`
	Request    string `json:"requestId,omitempty"`
	Candidate  string `json:"candidateId,omitempty"`
	Content    string `json:"sha256,omitempty"`
	RulesHash  string `json:"rulesHash,omitempty"`
	Tries      int    `json:"tries"`
	LastError  string `json:"lastError,omitempty"`
	Failures   int    `json:"failures"`
	Rejections int    `json:"rejections"`
	Until      int64  `json:"retryAfterUnix,omitempty"`
	Operation  string `json:"operation,omitempty"`
}
type journal struct {
	checkpoint
	Order   []string
	Review  []string
	Tickets map[string]validation.Constraints `json:"tickets,omitempty"`
	path    string
}

func openJournal(c Scope, token, cmd string, f map[string]string) (*journal, func(), error) {
	base, err := os.UserConfigDir()
	if err != nil {
		return nil, nil, err
	}
	dir := filepath.Join(base, "mtx", "checkpoints-v1")
	if err = os.MkdirAll(dir, 0700); err != nil {
		return nil, nil, err
	}
	if info, e := os.Lstat(dir); e != nil || !info.IsDir() || info.Mode().Perm()&0077 != 0 && filepath.Separator == '/' {
		return nil, nil, errors.New("unsafe checkpoint directory")
	}
	group, _, _ := strings.Cut(cmd, ".")
	scope := validation.Fingerprint([]string{c.Site, c.Profile, token, group, f["requirement"], f["kind"], f["stage"], f["candidate"], f["snapshot"]})
	path := filepath.Join(dir, scope+".json")
	unlock, err := lockState(path + ".lock")
	if err != nil {
		return nil, nil, err
	}
	j := &journal{path: path}
	b, err := os.ReadFile(path)
	if err == nil {
		err = json.Unmarshal(b, j)
	} else if os.IsNotExist(err) {
		err = nil
	}
	if err != nil {
		unlock()
		return nil, nil, err
	}
	if j.Tickets == nil {
		j.Tickets = map[string]validation.Constraints{}
	}
	return j, unlock, nil
}
func (j *journal) save() error {
	b, err := json.Marshal(j)
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(j.path), ".writing-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(b); err == nil {
		err = tmp.Sync()
	}
	if e := tmp.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp.Name(), j.path)
}
