// Package skills installs selected built-in skills without replacing user files.
package skills

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
)

//go:embed mtx-case-lookup/SKILL.md
var content []byte

//go:embed mtx-candidate-review/SKILL.md
var reviewContent []byte

//go:embed mtx-workflow/SKILL.md
var workflowContent []byte

const Workflow = "mtx-workflow"
const Name = "mtx-case-lookup"
const Review = "mtx-candidate-review"

func embedded(name string) ([]byte, error) {
	data := content
	switch name {
	case Workflow:
		// Ship one self-contained skill with the canonical review procedure.
		_, procedure, ok := bytes.Cut(reviewContent, []byte("\n---\n"))
		if !ok {
			return nil, errors.New("missing review procedure")
		}
		data = bytes.Join([][]byte{workflowContent, procedure}, []byte("\n"))
	case Review:
		data = reviewContent
	case Name:
	default:
		return nil, errors.New("unknown skill")
	}
	return data, nil
}

// Inventory returns the digest of the exact bytes installed, including the review procedure.
func Inventory() ([]map[string]string, error) {
	var items []map[string]string
	for _, name := range []string{Workflow, Review, Name} {
		data, err := embedded(name)
		if err != nil {
			return nil, err
		}
		_, rest, _ := bytes.Cut(data, []byte("\ndescription: "))
		description, _, ok := bytes.Cut(rest, []byte("\n"))
		if !ok || len(description) == 0 {
			return nil, errors.New("missing skill description")
		}
		items = append(items, map[string]string{"name": name, "description": string(description), "sha256": digest(data)})
	}
	return items, nil
}

func digest(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func resolve(agent, name string) (string, []byte, error) {
	data, err := embedded(name)
	if err != nil {
		return "", nil, err
	}
	var root string
	switch agent {
	case "codex":
		root = os.Getenv("CODEX_HOME")
		if root == "" {
			home, err := os.UserHomeDir()
			if err != nil {
				return "", nil, err
			}
			root = filepath.Join(home, ".codex")
		}
	case "claude-code", "zcode":
		home, err := os.UserHomeDir()
		if err != nil {
			return "", nil, err
		}
		dir := ".claude"
		if agent == "zcode" {
			dir = ".zcode"
		}
		root = filepath.Join(home, dir)
	default:
		return "", nil, errors.New("unknown agent")
	}
	if !filepath.IsAbs(root) {
		return "", nil, errors.New("absolute home required")
	}
	return filepath.Join(root, "skills", name, "SKILL.md"), data, nil
}

func matches(path string, data []byte) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() != int64(len(data)) {
		return false
	}
	saved, err := os.ReadFile(path)
	return err == nil && bytes.Equal(saved, data)
}

// Verify checks a local installation against the selected embedded procedure without writing.
func Verify(agent, name string) (string, error) {
	path, data, err := resolve(agent, name)
	if err != nil {
		return "", err
	}
	if !matches(path, data) {
		return "", errors.New("missing or modified skill")
	}
	return digest(data), nil
}

func Install(agent, name string) (string, error) {
	path, data, err := resolve(agent, name)
	if err != nil {
		return "", err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return "", err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if errors.Is(err, os.ErrExist) {
		if matches(path, data) {
			return path, nil
		}
		return "", err
	}
	if err != nil {
		return "", err
	}
	_, err = f.Write(data)
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		os.Remove(path)
		return "", err
	}
	return path, nil
}
