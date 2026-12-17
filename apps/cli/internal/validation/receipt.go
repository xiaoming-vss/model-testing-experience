package validation

import (
	"strings"
)

// Check identifiers echoed by closed DTOs after validating the response shape.
// A revision receipt identifies the new child, not the requested parent.
func BoundResponse(command string, flags map[string]string, data map[string]any) bool {
	for flag, field := range map[string]string{
		"project": "projectId", "sprint": "sprintId", "case": "caseId", "requirement": "requirementId", "kind": "kind", "stage": "stage",
		"goal": "goal", "attempt": "attemptId", "candidate": "candidateId", "snapshot": "snapshotId",
	} {
		if command == "review.submit" && flag == "candidate" {
			continue
		}
		if value, exists := data[field]; exists && flags[flag] != "" && value != flags[flag] {
			return false
		}
	}
	switch command {
	case "generation.plan":
		return data["regenerate"] == (flags["regenerate"] == "true")
	case "sprint.preview", "requirement.preview":
		id, _ := data["requestId"].(string)
		token, _ := data["previewToken"].(string)
		return strings.EqualFold(id, flags["request-id"]) && data["parentId"] == flags["project"]+flags["sprint"] && externalAttempt.MatchString(token)
	case "generation.run", "sprint.create", "requirement.create":
		id, _ := data["requestId"].(string)
		return strings.EqualFold(id, flags["request-id"])
	case "review.submit":
		return data["candidateId"] != flags["candidate"]
	case "sprint.list", "requirement.list", "case.list":
		flag := map[string]string{"sprint.list": "project", "requirement.list": "sprint", "case.list": "requirement"}[command]
		if want := flags[flag]; want != "" {
			for _, row := range data["items"].([]any) {
				if row.(map[string]any)[flag+"Id"] != want {
					return false
				}
			}
		}
	}
	return true
}
