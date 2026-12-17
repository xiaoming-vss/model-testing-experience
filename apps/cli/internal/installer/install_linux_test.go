package installer

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func fixture(t *testing.T, secret ed25519.PrivateKey, v string, broken, tamper bool) []byte {
	t.Helper()
	bin := []byte(fmt.Sprintf("#!/bin/sh\necho '{\"name\":\"mtx\",\"version\":\"%s\",\"contractVersion\":1}'\n", v))
	if broken {
		bin = []byte("#!/bin/sh\nexit 1\n")
	}
	doc, _ := json.Marshal(manifest{v, "linux-amd64", fmt.Sprintf("%x", sha256.Sum256(bin)), len(bin), 1})
	if tamper {
		bin[0] = 'x'
	}
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for name, data := range map[string][]byte{"manifest.json": doc, "manifest.sig": ed25519.Sign(secret, doc), "mtx": bin} {
		f, err := w.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = f.Write(data); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func TestSignedUpgrade(t *testing.T) {
	dir := t.TempDir()
	public, secret, _ := ed25519.GenerateKey(rand.Reader)
	_, foreign, _ := ed25519.GenerateKey(rand.Reader)
	old := fixture(t, secret, "0.2.1", false, false)
	next := fixture(t, secret, "0.2.10", false, false)
	if err := install(dir, old, public, ""); err != nil {
		t.Fatal(err)
	}
	check := func(v string) {
		target, e := os.Readlink(filepath.Join(dir, "mtx"))
		if e != nil || target != ".mtx-releases/"+v {
			t.Fatal(e, target)
		}
	}
	for _, bad := range [][]byte{old[:20], fixture(t, foreign, "0.2.2", false, false), fixture(t, secret, "0.2.2", false, true), fixture(t, secret, "0.2.2", true, false)} {
		if install(dir, bad, public, "") == nil {
			t.Fatal("bad upgrade accepted")
		}
		check("0.2.1")
	}
	if err := install(dir, next, public, ""); err != nil {
		t.Fatal(err)
	}
	if install(dir, old, public, "") == nil {
		t.Fatal("implicit downgrade")
	}
	check("0.2.10")
	if err := install(dir, nil, public, "0.2.1"); err != nil {
		t.Fatal(err)
	}
	check("0.2.1")
}

func TestUnmanaged(t *testing.T) {
	dir := t.TempDir()
	public, secret, _ := ed25519.GenerateKey(rand.Reader)
	if err := os.WriteFile(filepath.Join(dir, "mtx"), []byte("other"), 0600); err != nil {
		t.Fatal(err)
	}
	if install(dir, fixture(t, secret, "1.2.3", false, false), public, "") == nil {
		t.Fatal("replaced user file")
	}
}
