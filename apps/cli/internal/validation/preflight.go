package validation

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"unicode/utf8"
)

func Digest(s string) string   { v := sha256.Sum256([]byte(s)); return hex.EncodeToString(v[:]) }
func Fingerprint(v any) string { b, _ := json.Marshal(v); return Digest(string(b)) }
func obj(v any) map[string]any { m, _ := v.(map[string]any); return m }
func arr(v any) []any          { a, _ := v.([]any); return a }
func str(v any) string         { s, _ := v.(string); return s }

// Validate the subset used by MTX output schemas. Domain decisions remain server-side.
func (c Constraints) shape(s map[string]any, v any, path string, depth int) string {
	if depth > 64 {
		return "schema nesting limit"
	}
	if ref := str(s["$ref"]); ref != "" {
		def := obj(obj(c.Schema["$defs"])[strings.TrimPrefix(ref, "#/$defs/")])
		if def == nil {
			return path + ": unsupported schema reference"
		}
		return c.shape(def, v, path, depth+1)
	}
	if val, ok := s["const"]; ok && Fingerprint(val) != Fingerprint(v) {
		return path + ": const mismatch"
	}
	if values := arr(s["enum"]); len(values) > 0 && !slices.ContainsFunc(values, func(x any) bool { return Fingerprint(x) == Fingerprint(v) }) {
		return path + ": invalid enum"
	}
	for _, part := range arr(s["allOf"]) {
		if issue := c.shape(obj(part), v, path, depth+1); issue != "" {
			return issue
		}
	}
	if items := arr(v); items != nil {
		if n, _ := s["minItems"].(float64); float64(len(items)) < n {
			return path + ": too few items"
		}
		if s["uniqueItems"] == true {
			seen := map[string]bool{}
			for _, item := range items {
				key := Fingerprint(item)
				if seen[key] {
					return path + ": duplicate item"
				}
				seen[key] = true
			}
		}
	}
	switch s["type"] {
	case "object":
		m := obj(v)
		if m == nil {
			return path + ": expected object"
		}
		fields := obj(s["properties"])
		for _, k := range arr(s["required"]) {
			if _, ok := m[str(k)]; !ok {
				return path + "." + str(k) + ": required"
			}
		}
		for k, x := range m {
			field, ok := fields[k]
			if !ok {
				if s["additionalProperties"] == false {
					return path + ": unexpected field; use outputSchema.properties"
				}
				continue
			}
			if msg := c.shape(obj(field), x, path+"."+k, depth+1); msg != "" {
				return msg
			}
		}
	case "array":
		a := arr(v)
		if a == nil {
			return path + ": expected array"
		}
		for j, x := range a {
			if msg := c.shape(obj(s["items"]), x, fmt.Sprintf("%s[%d]", path, j), depth+1); msg != "" {
				return msg
			}
		}
	case "string":
		text, ok := v.(string)
		if !ok {
			return path + ": expected string"
		}
		n := float64(utf8.RuneCountInString(text))
		min, _ := s["minLength"].(float64)
		max, _ := s["maxLength"].(float64)
		if n < min || max > 0 && n > max || s["pattern"] == `\S` && strings.TrimSpace(text) == "" {
			return path + ": invalid text length or blank text"
		}
	case "boolean":
		if _, ok := v.(bool); !ok {
			return path + ": expected boolean"
		}
	}
	return ""
}

func (c Constraints) Validate(raw string) string {
	var out map[string]any
	if json.Unmarshal([]byte(raw), &out) != nil || out == nil {
		return "expected JSON object"
	}
	if c.Version != ContractVersion || c.Schema == nil {
		return "missing v2 rules; prepare first"
	}
	if msg := c.shape(c.Schema, out, "$", 0); msg != "" {
		return msg
	}
	if c.Parent == Fingerprint(out) {
		return "unchanged_revision: revise the parent before submitting"
	}
	switch c.Stage {
	case "requirement_analysis":
		return c.validateScope(out)
	case "case_names":
		return c.validatePoints(out)
	case "detailed_cases":
		return c.validateCases(out)
	}
	return "unsupported stage"
}
