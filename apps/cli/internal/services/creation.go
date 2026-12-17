package services

import (
	"strings"

	"mtx.local/cli/internal/validation"
)

func creationBody(command string, flags map[string]string) (any, string) {
	raw, valid := validation.ArtifactFile(flags["file"], 1<<20)
	if !valid || !validation.RequestID(flags["request-id"]) {
		return nil, "use --request-id UUID and --file with a UTF-8 JSON object up to 1 MiB"
	}
	payload := map[string]string{"content": raw, "requestId": flags["request-id"]}
	if strings.HasSuffix(command, ".create") {
		if !validation.DigestID(flags["preview"]) {
			return nil, "first run preview with the same parent, file and request-id; pass --preview TOKEN"
		}
		payload["previewToken"] = flags["preview"]
	}

	return payload, ""
}
