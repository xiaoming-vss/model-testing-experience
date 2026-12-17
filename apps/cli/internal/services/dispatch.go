package services

import (
	"strconv"
	"strings"
	"time"

	"mtx.local/cli/internal/checkpoint"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/platform"
	"mtx.local/cli/internal/validation"
)

func (r *Request) Execute(client platform.Client, profile, token string) (output.Result, int) {
	scope := checkpoint.Scope{Site: client.Site, Profile: profile}
	command, flags := r.command, r.flags
	if (command == "generation.wait" || command == "generation.progress" || command == "generation.cancel") && validation.DigestID(flags["attempt"]) {
		return output.Result{Code: 2, Message: "external attempts use external resume or review resume, not platform run commands", Data: nil}, 2
	}
	if command == "generation.wait" {
		seconds := 60
		if flags["timeout"] != "" {
			seconds, _ = strconv.Atoi(flags["timeout"])
		}
		return wait(client, r.path, token, flags["attempt"], r.shape, time.Duration(seconds)*time.Second)
	}
	return scope.Guard(command, token, flags, r.body, func() (output.Result, int) {
		reply, status := client.Call(r.path, token, r.body)
		return r.check(scope, token, reply, status)
	})
}

func (r *Request) check(scope checkpoint.Scope, token string, reply output.Result, status int) (output.Result, int) {
	command, flags := r.command, r.flags
	if status == 0 && (!validation.Matches(r.shape, reply.Data) || !validation.BoundResponse(command, flags, reply.Data.(map[string]any))) {
		status = 8
		reply = output.Result{}
	}
	if command == "review.get" && status == 0 {
		scope.ReconcileReview(token, flags, reply.Data.(map[string]any))
	}
	if status == 0 && (command == "external.prepare" || command == "review.prepare") {
		data, ok := reply.Data.(map[string]any)
		if !ok || !validation.ValidPacket(data, flags) {
			return output.Result{Code: 8, Message: "input identity or rules digest mismatch; prepare again before submitting", Data: nil}, 8
		}
	}
	if (status == 6 || status == 8) && command == "review.record" {
		return output.Result{Code: status, Message: "recording uncertain; run review get for the same candidate and snapshot before retrying", Data: nil}, status
	}
	if (status == 6 || status == 8) && command == "generation.cancel" {
		return output.Result{Code: status, Message: "cancellation uncertain; check generation progress for the same attempt", Data: nil}, status
	}
	if (command == "external.submit" || command == "review.submit") && (status == 6 || status == 8) {
		return output.Result{Code: status, Message: "submission uncertain; retry with the same attempt and identical file", Data: map[string]string{"attemptId": flags["attempt"]}}, status
	}
	if strings.HasSuffix(command, ".create") && (status == 6 || status == 8) {
		return output.Result{Code: status, Message: "creation uncertain; retry only with identical parent, file, preview and request-id", Data: map[string]string{"requestId": flags["request-id"]}}, status
	}
	if command == "generation.run" && (status == 6 || status == 8) {
		return output.Result{Code: status, Message: "dispatch uncertain; retry with identical arguments and request-id", Data: map[string]string{"requestId": flags["request-id"]}}, status
	}
	return reply, status
}
