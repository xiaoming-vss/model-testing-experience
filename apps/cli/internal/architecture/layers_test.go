// Package architecture checks production sources, including files for other OSes.
package architecture

import (
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path"
	"slices"
	"strconv"
	"strings"
	"testing"
)

// Direct dependencies only. A new package must declare its place in this graph.
var allowed = map[string][]string{
	"cmd/mtx":         {"app"},
	"cmd/mtx-install": {"installer"},
	"app":             {"catalog", "commands", "output", "skills"},
	"commands":        {"auth", "catalog", "credentials", "output", "platform", "services", "validation"},
	"services":        {"catalog", "checkpoint", "output", "platform", "validation"},
	"auth":            {"credentials", "output", "platform", "validation"},
	"credentials":     {"validation"},
	"platform":        {"output"},
	"checkpoint":      {"catalog", "output", "validation"},
	"validation":      {"catalog"},
	"catalog":         {}, "installer": {}, "output": {}, "skills": {},
}

func TestLayers(t *testing.T) {
	root := os.DirFS("../..")
	seen := map[string]bool{}
	for _, dir := range []string{"cmd", "internal"} {
		err := fs.WalkDir(root, dir, func(file string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if d.IsDir() || !strings.HasSuffix(file, ".go") || strings.HasSuffix(file, "_test.go") {
				return nil
			}
			pkg := strings.TrimPrefix(path.Dir(file), "internal/")
			deps, ok := allowed[pkg]
			if !ok {
				t.Errorf("%s: undeclared package %s", file, pkg)
			}
			seen[pkg] = true
			source, err := fs.ReadFile(root, file)
			if err != nil {
				return err
			}
			tree, err := parser.ParseFile(token.NewFileSet(), file, source, 0)
			if err != nil {
				return err
			}
			for _, spec := range tree.Imports {
				name, err := strconv.Unquote(spec.Path.Value)
				if err != nil {
					return err
				}
				if strings.HasPrefix(name, "mtx.local/cli/") && !slices.Contains(deps, strings.TrimPrefix(name, "mtx.local/cli/internal/")) {
					t.Errorf("%s: forbidden dependency %s", file, name)
				}
				if name == "os/exec" && pkg != "credentials" && pkg != "installer" {
					t.Errorf("%s: process execution outside credentials or installer", file)
				}
				if name == "net/http" && !slices.Contains([]string{"platform", "installer", "output"}, pkg) {
					t.Errorf("%s: HTTP outside transport", file)
				}
			}
			if dir == "cmd" {
				for _, decl := range tree.Decls {
					switch v := decl.(type) {
					case *ast.FuncDecl:
						if v.Name.Name != "main" || len(v.Body.List) != 1 {
							t.Errorf("%s: move implementation into internal", file)
						}
					case *ast.GenDecl:
						if v.Tok != token.IMPORT && !(pkg == "cmd/mtx-install" && v.Tok == token.VAR && len(v.Specs) == 1 && v.Specs[0].(*ast.ValueSpec).Names[0].Name == "publicKey") {
							t.Errorf("%s: unexpected entry point declaration", file)
						}
					}
				}
			}
			return nil
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	for pkg := range allowed {
		if !seen[pkg] {
			t.Errorf("missing package %s", pkg)
		}
	}
}
