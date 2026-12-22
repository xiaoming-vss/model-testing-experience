package auth

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"mtx.local/cli/internal/credentials"
	"mtx.local/cli/internal/output"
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

type pollingClient struct {
	platform.Client
	block bool
	calls int
}

func (c *pollingClient) Request(ctx context.Context, _ string, _ string, _ any) (output.Result, int) {
	c.calls++
	if c.block {
		<-ctx.Done()
		return output.Result{}, 6
	}
	return output.Result{Data: map[string]any{"state": "pending", "interval": float64(60)}}, 0
}

func TestPollDeadline(t *testing.T) {
	for _, phase := range []string{"wait", "request", "cancel"} {
		t.Run(phase, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				start := time.Now()
				parent, cancel := context.WithCancel(t.Context())
				defer cancel()
				expected := time.Second
				if phase == "cancel" {
					expected = time.Millisecond
					time.AfterFunc(expected, cancel)
				}
				client := &pollingClient{block: phase == "request"}
				_, status := pollDevice(parent, start.Add(time.Second), client, credentials.Store{}, io.Discard, "secret")
				if status != 3 || client.calls != 1 || time.Since(start) != expected {
					t.Fatalf("status=%d calls=%d elapsed=%s", status, client.calls, time.Since(start))
				}
			})
		})
	}
}
