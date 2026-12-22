package catalog

import (
	"embed"
	"encoding/json"
)

//go:embed functional/*.json
var functional embed.FS

// FunctionalSchema is the shared authoring contract. The platform additionally
// restricts external submissions and supplies those rules with each attempt.
func FunctionalSchema(stage string) (map[string]any, error) {
	raw, err := functional.ReadFile("functional/" + stage + ".json")
	if err != nil {
		return nil, err
	}
	var schema map[string]any
	err = json.Unmarshal(raw, &schema)
	return schema, err
}
