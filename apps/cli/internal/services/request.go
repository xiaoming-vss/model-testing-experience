package services

import (
	"encoding/json"
	"maps"
	"slices"
	"strings"

	"mtx.local/cli/internal/catalog"
	"mtx.local/cli/internal/output"
	"mtx.local/cli/internal/validation"
)

// Request keeps the path, response contract and body bound to the same input.
type Request struct {
	command, path string
	flags         map[string]string
	shape         catalog.Shape
	body          any
}

// Prepare validates the command and captures file contents before credential access.
func Prepare(c catalog.Contract, command string, flags map[string]string) (*Request, *output.Result) {
	wire := command
	if alias := catalog.LocalParameters(command); alias != "" {
		wire = alias
	}
	raw, ok := c.Commands[wire]
	if !ok {
		return nil, &output.Result{Code: 2}
	}
	var op catalog.Operation
	if json.Unmarshal(raw, &op) != nil {
		return nil, &output.Result{Code: 8}
	}
	path, ok := validation.QueryPath(op, flags)
	if !ok {
		return nil, &output.Result{Code: 2}
	}
	if (strings.HasPrefix(command, "review.") || strings.HasPrefix(command, "external.")) && !slices.Contains([]string{"requirement_analysis", "case_names", "detailed_cases"}, flags["stage"]) {
		return nil, &output.Result{Code: 2}
	}
	if (command == "generation.wait" || command == "generation.progress" || command == "generation.cancel") && validation.DigestID(flags["attempt"]) {
		return nil, &output.Result{Code: 2, Message: "external attempts use external resume or review resume, not platform run commands", Data: nil}
	}
	body, message, ok := payload(wire, flags)
	if !ok {
		return nil, &output.Result{Code: 2, Message: message}
	}
	if (op.Method == "POST") != (body != nil) {
		return nil, &output.Result{Code: 8}
	}
	return &Request{command: command, path: path, flags: maps.Clone(flags), shape: op.Response.Properties["data"], body: body}, nil
}

func payload(command string, flags map[string]string) (any, string, bool) {
	var body any
	ok := true
	switch command {
	case "sprint.preview", "sprint.create", "requirement.preview", "requirement.create":
		payload, issue := creationBody(command, flags)
		return payload, issue, issue == ""
	case "review.record":
		var raw string
		raw, ok = validation.ArtifactFile(flags["file"], 256<<10)
		body = map[string]string{"content": raw}
	case "external.submit", "review.submit":
		body, ok = validation.ExternalBody(flags["attempt"], flags["file"])
	case "generation.run":
		if flags["connection"] == "" || !validation.RequestID(flags["request-id"]) {
			return nil, "", false
		}
		body = runInput{flags["connection"], flags["request-id"], flags["repository"]}
	case "generation.cancel":
		body = struct{}{}
	}
	if !ok {
		return nil, "check attempt and file: regular UTF-8 JSON object, max 256 KiB for review.record or 2 MiB for submit", false
	}

	return body, "", true
}
