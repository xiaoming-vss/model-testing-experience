package auth

import (
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"mtx.local/cli/internal/platform"
)

type failingStore struct{ calls int }

func (s *failingStore) ClearAccess() error {
	s.calls++
	return errors.New("private keyring details")
}

func TestLogoutCleanupWarning(t *testing.T) {
	for _, code := range []int{200, 403} {
		t.Run(http.StatusText(code), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(code)
				fmt.Fprint(w, `{"code":0,"message":"ok"}`)
			}))
			defer server.Close()
			var log strings.Builder
			store := &failingStore{}
			result, status := Logout(platform.Client{Site: server.URL}, store, "token", &log)
			if code != 200 {
				if status == 0 || store.calls != 0 || log.Len() != 0 {
					t.Fatal("cleanup attempted or success reported on failed revoke")
				}
				return
			}
			if status != 0 || !result.Data.(map[string]bool)["revoked"] || store.calls != 1 {
				t.Fatal("lost remote revoke result")
			}
			warning := log.String()
			if !strings.Contains(warning, "revoked remotely") || !strings.Contains(warning, "keyring") || strings.Contains(warning, "private") {
				t.Fatalf("unexpected warning %q", warning)
			}
		})
	}
}
