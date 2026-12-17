// Package catalog exposes only the frozen offline contract. It has no transport.
package catalog

import (
	_ "embed"
	"encoding/json"
	"sort"
)

//go:generate python3 ../../../../scripts/generate_agent_contract.py
//go:embed contract.json
var data []byte

type Contract struct {
	Version  int                        `json:"version"`
	Commands map[string]json.RawMessage `json:"commands"`
	Schemas  map[string]json.RawMessage `json:"schemas"`
}

func Load() (Contract, error) {
	var c Contract
	err := json.Unmarshal(data, &c)
	return c, err
}

func (c Contract) Names() []string {
	names := make([]string, 0, len(c.Commands))
	for name := range c.Commands {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

type Operation struct {
	Method     string
	Path       string
	Available  bool
	Parameters map[string]struct {
		In, Name string
		Schema   struct {
			Type    string
			Maximum int
			Enum    []string
		}
	}
	Response struct{ Properties map[string]Shape }
}
type Shape struct {
	MinLength  int
	Type       any
	Properties map[string]Shape
	Items      *Shape
	Enum       []string
}

// LocalParameters reuses the wire parameter descriptions without publishing new services.
func LocalParameters(command string) string {
	switch command {
	case "external.validate":
		return "external.submit"
	case "review.validate":
		return "review.submit"
	case "external.resume":
		return "external.prepare"
	case "review.resume":
		return "review.prepare"
	case "generation.resume":
		return "generation.status"
	}
	return ""
}
