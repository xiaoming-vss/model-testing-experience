package output

import (
	"encoding/json"
	"fmt"
	"io"
)

type Result struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
	Data    any    `json:"data"`
}

// Write emits one JSON response and keeps diagnostics on a separate stream.
func Write(out, diagnostic io.Writer, value any) int {
	if err := json.NewEncoder(out).Encode(value); err != nil {
		fmt.Fprintln(diagnostic, "output failed")
		return 5
	}
	return 0
}
