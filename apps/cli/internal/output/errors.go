package output

import (
	"net/http"
	"regexp"
	"strings"
)

var safeCreateError = regexp.MustCompile("^(invalid_creation_input|preview_mismatch|preview_expired|name_conflict|request_conflict|creation_conflict)$")

func creationAdvice(code string) string {
	switch code {
	case "invalid_creation_input":
		return "check name and fields; sprint requires startTime and endTime with timezone; requirement accepts optional plain documentContent"
	case "preview_mismatch", "preview_expired":
		return "repeat preview for the correct target and input; review before creating"
	case "name_conflict":
		return "name already exists in this parent; inspect the existing record, do not auto-rename"
	case "request_conflict":
		return "request-id already used with other input; inspect the original receipt"
	default:
		return "concurrent conflict; verify the original request before retrying"
	}
}

var safeExternalError = regexp.MustCompile(`^(invalid_review|duplicate_question|unknown_question|answer_exists|ask_user|check_exists|check_required|upstream_changed|unchanged_revision|review_(unchecked|ask_user|investigate|upstream|limit|user_decision|revised)|invalid_json|rules_unavailable|stale_or_foreign_packet|attempt_content_changed|stage_active|upstream_unavailable|candidate_changed|schema:[a-zA-Z0-9_.$]{1,160}:[a-zA-Z]+|source_or_content:(cases|testObjects|testPoints|reviewIssues|nonTestableBlocks|assertionEvidence|historicalCaseFindings|pendingTestPoints|pendingConfirmations|impactAreas|risks|openQuestions)(\.[0-9]+(\.[a-zA-Z]+)?)?|steps:cases\.[0-9]+\.expected_results|duplicate:cases\.case_id|source:assertionEvidence|source:cases\.sourcePoints)$`)

func IsRejection(message string) bool { return safeExternalError.MatchString(message) }

// Sanitize drops untrusted error payloads and allows only documented messages.
func Sanitize(reply *Result, path string, status int) {
	creationPath := strings.HasSuffix(path, "/preview") || strings.HasSuffix(path, "/sprints") || strings.HasSuffix(path, "/requirements")
	if creationPath && safeCreateError.MatchString(reply.Message) {
		reply.Data = map[string]string{"hint": creationAdvice(reply.Message)}
	} else {
		reply.Data = nil
		if !(strings.HasSuffix(path, "/external") || strings.HasSuffix(path, "/review") || strings.HasSuffix(path, "/revision")) || !safeExternalError.MatchString(reply.Message) {
			reply.Message = http.StatusText(status)
		}
	}
}
