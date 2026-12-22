package auth

import (
	"context"
	"fmt"
	"io"
	"strings"
	"time"

	"mtx.local/cli/internal/credentials"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/platform"
	"mtx.local/cli/internal/validation"
)

type Options struct {
	Resume, NoWait, Generation, Platform, External, Review bool
	Creation                                               []string
}

func Login(client platform.Client, store credentials.Store, opts Options, log io.Writer) (output.Result, int) {
	secret := ""
	if !opts.Resume {
		operations := []string{"project:read", "sprint:read", "requirement:read", "case:read"}
		operations = append(operations, opts.Creation...)
		if opts.Generation || opts.Platform || opts.External || opts.Review {
			operations = append(operations, "generation:read", "candidate:read")
		}
		if opts.Review {
			operations = append(operations, "generation:self-check")
		}
		if opts.External {
			operations = append(operations, "generation:external")
		}
		if opts.Platform {
			operations = append(operations, "generation:run", "generation:cancel")
		}
		req := map[string]any{"clientName": "MTX CLI / " + store.Profile, "operations": operations}
		r, status := client.Call("/v1/agent-auth/device", "", req)
		if status != 0 {
			return r, status
		}
		data, _ := r.Data.(map[string]any)
		secret, _ = data["deviceCode"].(string)
		uri, _ := data["verificationUri"].(string)
		code, _ := data["userCode"].(string)
		if secret == "" || !validation.Identifier(code) || !strings.HasSuffix(uri, "/agent-hub/authorize") || !platform.ValidSite(strings.TrimSuffix(uri, "/agent-hub/authorize")) {
			return output.Result{}, 8
		}
		if e := store.SavePending(secret); e != nil {
			return output.Result{}, 3
		}
		if opts.NoWait {
			return output.Result{Code: 0, Message: "pending", Data: map[string]string{"verificationUri": uri, "userCode": code, "profile": store.Profile}}, 0
		}
		fmt.Fprintln(log, "Open", uri, "and verify code", code)
	} else {
		var e error
		secret, e = store.Pending()
		if e != nil || secret == "" {
			return output.Result{}, 3
		}
	}
	return pollDevice(context.Background(), time.Now().Add(10*time.Minute), client, store, log, secret)
}

type deviceClient interface {
	Request(context.Context, string, string, any) (output.Result, int)
	Call(string, string, any) (output.Result, int)
}

func pollDevice(parent context.Context, deadline time.Time, client deviceClient, store credentials.Store, log io.Writer, secret string) (output.Result, int) {
	ctx, cancel := context.WithDeadline(parent, deadline)
	defer cancel()
	for ctx.Err() == nil {
		r, status := client.Request(ctx, "/v1/agent-auth/exchange", "", map[string]string{"deviceCode": secret})
		if ctx.Err() != nil {
			break
		}
		if status != 0 {
			return r, status
		}
		d, _ := r.Data.(map[string]any)
		switch d["state"] {
		case "slow_down", "pending":
			wait, _ := d["interval"].(float64)
			if wait < 5 || wait > 60 {
				return output.Result{}, 8
			}
			timer := time.NewTimer(time.Duration(wait) * time.Second)
			select {
			case <-ctx.Done():
				timer.Stop()
				return output.Result{}, 3
			case <-timer.C:
			}
		case "issued":
			token, _ := d["accessToken"].(string)
			if !credentials.ValidDeviceToken(token) {
				return output.Result{}, 8
			}
			if e := store.SaveAccess(token); e != nil {
				_, _ = client.Call("/v1/agent/session/revoke", token, struct{}{})
				return output.Result{}, 3
			}

			if err := store.ClearPending(); err != nil {
				fmt.Fprintln(log, "Warning: login succeeded, but pending device code cleanup failed. Remove the pending MTX entry for this site and profile from your keyring.")
			}
			return output.Result{Code: 0, Message: "ok", Data: map[string]any{"profile": store.Profile, "expiresAt": d["expiresAt"]}}, 0
		default:
			return output.Result{}, 8
		}
	}
	return output.Result{}, 3
}

type accessStore interface{ ClearAccess() error }

func Logout(client platform.Client, store accessStore, token string, log io.Writer) (output.Result, int) {
	r, status := client.Call("/v1/agent/session/revoke", token, struct{}{})
	if status == 0 {
		if err := store.ClearAccess(); err != nil {
			fmt.Fprintln(log, "Warning: session revoked remotely, but local credential cleanup failed. Remove the MTX access entry for this site and profile from your keyring.")
		}
		r.Data = map[string]bool{"revoked": true}
	}
	return r, status
}
