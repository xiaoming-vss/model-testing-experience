package installer

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const maxPackage = 64 << 20

var versionPattern = regexp.MustCompile(`^(0|[1-9][0-9]{0,7})\.(0|[1-9][0-9]{0,7})\.(0|[1-9][0-9]{0,7})$`)

type manifest struct {
	Version  string `json:"version"`
	Platform string `json:"platform"`
	Digest   string `json:"sha256"`
	Size     int    `json:"size"`
	Contract int    `json:"contractVersion"`
}

func bounded(r io.Reader, limit int64) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, errors.New("invalid or oversized input")
	}
	return data, nil
}

func download(address string) ([]byte, error) {
	u, err := url.Parse(address)
	if err != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" ||
		(u.Scheme != "https" && !(u.Scheme == "http" && slices.Contains([]string{"localhost", "127.0.0.1", "::1"}, u.Hostname()))) {
		return nil, errors.New("expected HTTPS or localhost URL")
	}
	client := http.Client{Timeout: 90 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := client.Get(address)
	if err != nil {
		return nil, errors.New("download failed")
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("download returned %d", resp.StatusCode)
	}
	return bounded(resp.Body, maxPackage)
}

func verify(data []byte, key ed25519.PublicKey) (manifest, []byte, error) {
	var m manifest
	bad := errors.New("invalid MTX package")
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil || len(z.File) != 3 {
		return m, nil, bad
	}
	parts := map[string][]byte{}
	for _, f := range z.File {
		limit, ok := map[string]int64{"mtx": maxPackage, "manifest.json": 4096, "manifest.sig": 64}[f.Name]
		if !ok || parts[f.Name] != nil {
			return m, nil, bad
		}
		r, e := f.Open()
		if e != nil {
			return m, nil, bad
		}
		b, e := bounded(r, limit)
		r.Close()
		if e != nil {
			return m, nil, bad
		}
		parts[f.Name] = b
	}
	if len(key) != ed25519.PublicKeySize || !ed25519.Verify(key, parts["manifest.json"], parts["manifest.sig"]) {
		return m, nil, errors.New("untrusted manifest")
	}
	bin := parts["mtx"]
	if json.Unmarshal(parts["manifest.json"], &m) != nil || !versionPattern.MatchString(m.Version) || m.Contract != 1 || m.Platform != runtime.GOOS+"-"+runtime.GOARCH || m.Size != len(bin) || m.Size == 0 || fmt.Sprintf("%x", sha256.Sum256(bin)) != m.Digest {
		return m, nil, bad
	}
	return m, bin, nil
}

func older(a, b string) bool {
	x, y := strings.Split(a, "."), strings.Split(b, ".")
	for i := range x {
		l, _ := strconv.Atoi(x[i])
		r, _ := strconv.Atoi(y[i])
		if l != r {
			return l < r
		}
	}
	return false
}

func probe(binary string, m manifest) error {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	out, e := exec.CommandContext(ctx, binary, "version").Output()
	var info struct {
		Name, Version   string
		ContractVersion int
	}
	if e != nil || json.Unmarshal(out, &info) != nil || info.Name != "mtx" || info.Version != m.Version || info.ContractVersion != m.Contract {
		return errors.New("mtx version self-test failed")
	}
	return nil
}

// Keep the signed package for explicit rollback. Never execute a previously
// installed binary without re-verifying its package and staging it again.
func install(dir string, data []byte, key ed25519.PublicKey, rollback string) error {
	root := filepath.Join(dir, ".mtx-releases")
	if err := os.MkdirAll(root, 0700); err != nil {
		return err
	}
	lock, err := os.Open(root)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return err
	}
	if rollback != "" {
		if !versionPattern.MatchString(rollback) {
			return errors.New("invalid rollback version")
		}
		data, err = readFile(filepath.Join(root, rollback+".zip"))
		if err != nil {
			return err
		}
	}
	m, bin, err := verify(data, key)
	if err != nil {
		return err
	}
	if rollback != "" && rollback != m.Version {
		return errors.New("wrong rollback package")
	}
	target := filepath.Join(dir, "mtx")
	prev, err := os.Readlink(target)
	if err == nil {
		old := strings.TrimPrefix(prev, ".mtx-releases/")
		if !versionPattern.MatchString(old) || prev == old {
			return errors.New("refusing to replace unmanaged mtx link")
		}
		if rollback == "" && older(m.Version, old) {
			return errors.New("downgrade requires explicit --rollback VERSION")
		}
	} else if !os.IsNotExist(err) {
		return errors.New("refusing to replace unmanaged mtx")
	}
	pkg := filepath.Join(root, m.Version+".zip")
	if existing, e := readFile(pkg); e == nil {
		if !bytes.Equal(existing, data) {
			return errors.New("version already bound to different package")
		}
	} else if !os.IsNotExist(e) {
		return e
	}
	stage, err := os.MkdirTemp(root, ".stage-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(stage)
	exe := filepath.Join(stage, "mtx")
	if err = os.WriteFile(exe, bin, 0700); err != nil {
		return err
	}
	if err = probe(exe, m); err != nil {
		return err
	}
	tmp := filepath.Join(stage, "bundle")
	if err = os.WriteFile(tmp, data, 0600); err != nil {
		return err
	}
	if err = os.Rename(tmp, pkg); err != nil {
		return err
	}
	if err = os.Rename(exe, filepath.Join(root, m.Version)); err != nil {
		return err
	}
	link := filepath.Join(stage, "link")
	if err = os.Symlink(filepath.Join(".mtx-releases", m.Version), link); err != nil {
		return err
	}
	if err = os.Rename(link, target); err != nil {
		return err
	}
	fmt.Printf("Installed mtx %s at %s\n", m.Version, target)
	return nil
}
func readFile(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return bounded(f, maxPackage)
}
func Run(publicKey string) error {
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	dir := flag.String("dir", filepath.Join(home, ".local", "bin"), "installation directory")
	address := flag.String("url", "", "download signed zip")
	file := flag.String("bundle", "", "offline signed zip")
	rollback := flag.String("rollback", "", "restore a previously installed version")
	flag.Parse()
	count := 0
	for _, v := range []string{*address, *file, *rollback} {
		if v != "" {
			count++
		}
	}
	if count != 1 || flag.NArg() != 0 {
		return errors.New("select one of --url, --bundle or --rollback")
	}
	key, e := hex.DecodeString(publicKey)
	if e != nil || len(key) != ed25519.PublicKeySize {
		return errors.New("installer has no pinned key")
	}
	var data []byte
	if *address != "" {
		data, err = download(*address)
	} else if *file != "" {
		data, err = readFile(*file)
	}
	if err != nil {
		return err
	}
	return install(*dir, data, key, *rollback)
}
