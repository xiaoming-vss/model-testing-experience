package credentials

import (
	"context"
	"errors"
	"io"
	"os/exec"
	"runtime"
	"strings"
	"time"
	"unicode"

	"mtx.local/cli/internal/validation"
)

type Store struct{ Site, Profile string }

func (c Store) key(action, kind, secret string) (string, error) {
	if runtime.GOOS != "linux" || !validation.Identifier(c.Profile) {
		return "", errors.New("Linux keyring and profile required")
	}
	args := []string{action}
	if action == "store" {
		args = append(args, "--label=MTX "+c.Profile)
	}
	args = append(args, "mtx-site", c.Site, "mtx-profile", c.Profile, "mtx-kind", kind)
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/secret-tool", args...)
	cmd.Stdin = strings.NewReader(secret)
	b, e := cmd.Output()
	return strings.TrimSpace(string(b)), e
}

func (c Store) Pending() (string, error)      { return c.key("lookup", "pending", "") }
func (c Store) SavePending(code string) error { _, err := c.key("store", "pending", code); return err }
func (c Store) SaveAccess(token string) error {
	_, err := c.key("store", "access", token)
	return err
}
func (c Store) ClearPending() error { _, err := c.key("clear", "pending", ""); return err }
func (c Store) ClearAccess() error {
	if c.Profile == "" {
		return nil
	} // PAT supplied via stdin.
	_, err := c.key("clear", "access", "")
	return err
}
func (c Store) Token(in io.Reader) (string, bool) {
	if c.Profile == "" {
		b, err := io.ReadAll(io.LimitReader(in, 257))
		token := strings.TrimSpace(string(b))
		return token, err == nil && len(b) <= 256 && validToken(token, "mtx_pat_")
	}
	token, err := c.key("lookup", "access", "")
	return token, err == nil && ValidDeviceToken(token)
}

func validToken(token, prefix string) bool {
	suffix, ok := strings.CutPrefix(token, prefix)
	return ok && suffix != "" && strings.IndexFunc(suffix, func(r rune) bool {
		return unicode.IsSpace(r) || unicode.IsControl(r)
	}) == -1
}

func ValidDeviceToken(token string) bool { return validToken(token, "mtx_device_") }
