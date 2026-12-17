package validation

import (
	"math"
	"net/url"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"

	"mtx.local/cli/internal/catalog"
)

func QueryPath(op catalog.Operation, flags map[string]string) (string, bool) {
	path := op.Path
	if !op.Available || !strings.HasPrefix(path, "/v1/agent/") {
		return "", false
	}
	q := url.Values{}
	for flag, value := range flags {
		p, ok := op.Parameters[flag]
		if !ok {
			return "", false
		}
		if flag == "file" && p.In == "body" {
			continue
		}
		switch p.Schema.Type {
		case "integer":
			n, e := strconv.Atoi(value)
			if e != nil || n < 1 || n > math.MaxInt32 || p.Schema.Maximum > 0 && n > p.Schema.Maximum {
				return "", false
			}
		case "boolean":
			if value != "true" && value != "false" {
				return "", false
			}
		case "string":
			if !idPattern.MatchString(value) || len(p.Schema.Enum) > 0 && !slices.Contains(p.Schema.Enum, value) {
				return "", false
			}
		default:
			return "", false
		}
		if p.In == "path" {
			path = strings.ReplaceAll(path, "{"+p.Name+"}", value)
		} else if p.In == "query" {
			q.Set(p.Name, value)
		}
	}
	if len(q) > 0 {
		path += "?" + q.Encode()
	}
	return path, !strings.Contains(path, "{")
}

// Closed DTOs prevent an expanded or incompatible server response reaching the model.
func Matches(s catalog.Shape, v any) bool {
	if len(s.Enum) > 0 {
		str, ok := v.(string)
		return ok && slices.Contains(s.Enum, str)
	}
	if types, ok := s.Type.([]any); ok {
		for _, t := range types {
			s.Type = t
			if Matches(s, v) {
				return true
			}
		}
		return false
	}
	switch s.Type {
	case "object":
		data, ok := v.(map[string]any)
		if !ok || len(data) != len(s.Properties) {
			return false
		}
		for key, child := range s.Properties {
			val, present := data[key]
			if !present || !Matches(child, val) {
				return false
			}
		}
		return true
	case "array":
		items, ok := v.([]any)
		if !ok || s.Items == nil {
			return false
		}
		for _, it := range items {
			if !Matches(*s.Items, it) {
				return false
			}
		}
		return true
	case "boolean":
		_, ok := v.(bool)
		return ok
	case "string":
		str, ok := v.(string)
		return ok && (s.MinLength == 0 || utf8.RuneCountInString(str) >= s.MinLength)
	case "null":
		return v == nil
	case "integer":
		n, ok := v.(float64)
		return ok && n >= 0 && n == math.Trunc(n)
	}
	return false
}
