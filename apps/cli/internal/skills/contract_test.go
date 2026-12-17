package skills

import (
	"encoding/json"
	"regexp"
	"strings"
	"testing"

	"mtx.local/cli/internal/catalog"
)

// Check the actual installed procedures against the same catalog as the binary.
// Login, offline utilities and credential flags are outside the business catalog.
func TestSkillExamplesUseRegisteredOperations(t *testing.T) {
	c, err := catalog.Load()
	if err != nil {
		t.Fatal(err)
	}
	commands := regexp.MustCompile("(?m)(?:^|`)(mtx [a-z][^\x60\n]*)")
	for _, name := range []string{Name, Review, Workflow} {
		data, err := embedded(name)
		if err != nil {
			t.Fatal(err)
		}
		for _, match := range commands.FindAllSubmatch(data, -1) {
			words := strings.Fields(string(match[1]))
			if len(words) < 3 || words[1] == "skill" || words[1] == "schema" {
				continue
			}
			key := words[1] + "." + words[2]
			if key == "auth.login" || key == "auth.resume" {
				continue
			}
			if alias := catalog.LocalParameters(key); alias != "" {
				key = alias
			}
			var op catalog.Operation
			if json.Unmarshal(c.Commands[key], &op) != nil || !op.Available {
				t.Errorf("%s: unregistered command %s", name, key)
				continue
			}
			for _, arg := range words[3:] {
				flag, ok := strings.CutPrefix(arg, "--")
				if !ok || flag == "site" || flag == "profile" || flag == "pat-stdin" {
					continue
				}
				if _, exists := op.Parameters[flag]; !exists {
					t.Errorf("%s: unknown flag %s for %s", name, flag, key)
				}
			}
		}
	}
}
