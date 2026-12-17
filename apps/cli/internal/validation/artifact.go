package validation

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"unicode/utf8"
)

// Keep artifact bytes out of process arguments and preserve them for exact replay.
func ExternalBody(attempt, path string) (any, bool) {
	if !externalAttempt.MatchString(attempt) || path == "" {
		return nil, false
	}
	raw, ok := ArtifactFile(path, 2<<20)
	if !ok {
		return nil, false
	}
	return map[string]string{"attemptId": attempt, "content": raw}, true
}

func ArtifactFile(path string, limit int64) (string, bool) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > limit {
		return "", false
	}
	file, err := os.Open(path)
	if err != nil {
		return "", false
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(info, opened) {
		return "", false
	}
	raw, err := io.ReadAll(io.LimitReader(file, limit+1))
	if err != nil || int64(len(raw)) > limit || !utf8.Valid(raw) || !json.Valid(raw) || bytes.TrimSpace(raw)[0] != '{' {
		return "", false
	}
	return string(raw), true
}
