package platform

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"time"

	"mtx.local/cli/internal/output"
)

type Client struct{ Site string }

func ValidSite(site string) bool {
	u, e := url.Parse(site)
	if e != nil || u.Hostname() == "" || u.User != nil || site != u.Scheme+"://"+u.Host {
		return false
	}
	if strings.HasSuffix(u.Host, ":") {
		return false
	}
	if port := u.Port(); port != "" {
		n, err := strconv.ParseUint(port, 10, 16)
		if err != nil || n == 0 {
			return false
		}
	}
	return u.Scheme == "https" || u.Scheme == "http" && slices.Contains([]string{"localhost", "127.0.0.1", "::1"}, u.Hostname())
}

func (c Client) Call(path, token string, body any) (output.Result, int) {
	return c.Request(context.Background(), path, token, body)
}

func (c Client) Request(ctx context.Context, path, token string, body any) (output.Result, int) {
	method := "GET"
	var b []byte
	if body != nil {
		method = "POST"
		var err error
		b, err = json.Marshal(body)
		if err != nil {
			return output.Result{}, 2
		}
	}
	req, err := http.NewRequestWithContext(ctx, method, c.Site+path, bytes.NewReader(b))
	if err != nil {
		return output.Result{}, 2
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	transport := http.Client{Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := transport.Do(req)
	if err != nil {
		return output.Result{}, 6
	}
	defer res.Body.Close()
	const limit = 8 << 20
	raw, err := io.ReadAll(io.LimitReader(res.Body, limit+1))
	var wire struct {
		Code    *int
		Message string
		Data    any
	}
	if err != nil || len(raw) > limit || json.Unmarshal(raw, &wire) != nil || wire.Code == nil || wire.Message == "" {
		return output.Result{}, 8
	}
	reply := output.Result{Code: *wire.Code, Message: wire.Message, Data: wire.Data}
	if res.StatusCode != 200 || reply.Code != 0 {
		status := 5
		switch {
		case res.StatusCode == 401 || reply.Code == 1003:
			status = 3
		case res.StatusCode == 403:
			status = 4
		case res.StatusCode == 429 || res.StatusCode >= 500:
			status = 6
		}
		output.Sanitize(&reply, path, res.StatusCode)
		if reply.Code == 0 {
			reply.Code = res.StatusCode
		}
		return reply, status
	}
	reply.Message = "ok"
	return reply, 0
}
