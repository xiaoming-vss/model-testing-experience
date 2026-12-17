package services

import (
	"context"
	"time"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/platform"
	"mtx.local/cli/internal/validation"
)

type runInput struct {
	Connection string `json:"connectionId"`
	RequestID  string `json:"requestId"`
	Repository string `json:"sourceRepositoryId,omitempty"`
}

func wait(c platform.Client, path, token, attempt string, shape catalog.Shape, timeout time.Duration) (output.Result, int) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	var latest any
	for {
		reply, status := c.Request(ctx, path, token, nil)
		if ctx.Err() != nil {
			break
		}
		if status != 0 {
			return reply, status
		}
		if !validation.Matches(shape, reply.Data) || reply.Data.(map[string]any)["attemptId"] != attempt {
			return output.Result{}, 8
		}
		latest = reply.Data
		switch latest.(map[string]any)["status"] {
		case "success":
			return reply, 0
		case "failed", "error", "canceled":
			return output.Result{Code: 5, Message: "generation did not succeed", Data: latest}, 5
		}
		select {
		case <-ctx.Done():
			return output.Result{Code: 6, Message: "wait timed out; no cancellation requested", Data: latest}, 6
		case <-time.After(2 * time.Second):
		}
	}
	return output.Result{Code: 6, Message: "wait timed out; no cancellation requested", Data: latest}, 6
}
