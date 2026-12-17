"""Publish immutable, privately signed Linux pilot assets into Studio's static tree."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive(path, files):
    with zipfile.ZipFile(path, "x") as out:
        for name, source in files.items():
            entry = zipfile.ZipInfo(name)
            entry.external_attr = (0o100755 if name == "mtx-install" else 0o100644) << 16
            out.writestr(entry, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def publish(root: Path, key: Path):
    key = key.expanduser().resolve(strict=True)
    if key.is_relative_to(root) or not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Use a private signing key outside the checkout with mode 0600")
    public = subprocess.check_output(["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"])
    if len(public) != 44 or public[:12].hex() != "302a300506032b6570032100":
        raise ValueError("Expected Ed25519 signing key")
    cli = root / "apps/cli"
    dest = root / "apps/studio/public/agent-dist"
    dest.mkdir(exist_ok=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_agent_cli_sources",
            "tests.test_agent_cli_contract",
        ],
        cwd=root,
        check=True,
    )
    env = dict(
        os.environ,
        CGO_ENABLED="0",
        GOOS="linux",
        GOARCH="amd64",
        GOPROXY="off",
        GOTOOLCHAIN="local",
    )
    cmd = ["go", "build", "-trimpath", "-buildvcs=false"]
    scratch = root / ".runtime"
    scratch.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        stage = Path(temp)
        output = stage / "release"
        output.mkdir()
        binary = stage / "mtx"
        installer = output / "mtx-install"
        package = output / "mtx-linux-amd64.zip"
        offline = output / "mtx-offline-linux-amd64.zip"
        subprocess.run([*cmd, "-o", binary, "./cmd/mtx"], cwd=cli, env=env, check=True)
        info = json.loads(subprocess.check_output([binary, "version"]))
        version = info["version"]
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError("Publish only numbered releases")
        subprocess.run(
            [
                *cmd,
                "-ldflags",
                "-X main.publicKey=" + public[12:].hex(),
                "-o",
                installer,
                "./cmd/mtx-install",
            ],
            cwd=cli,
            env=env,
            check=True,
        )
        manifest = stage / "manifest.json"
        signature = stage / "manifest.sig"
        metadata = {
            "version": version,
            "contractVersion": info["contractVersion"],
            "platform": "linux-amd64",
            "sha256": sha(binary),
            "size": binary.stat().st_size,
        }
        manifest.write_text(json.dumps(metadata, sort_keys=True))
        subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-rawin",
                "-inkey",
                key,
                "-in",
                manifest,
                "-out",
                signature,
            ],
            check=True,
        )
        archive(
            package,
            {"manifest.json": manifest, "manifest.sig": signature, "mtx": binary},
        )
        archive(offline, {installer.name: installer, package.name: package})
        subprocess.run([installer, "--dir", stage / "check", "--bundle", package], check=True)
        current = {
            **metadata,
            "installerSha256": sha(installer),
            "offlineSha256": sha(offline),
            "keyFingerprint": hashlib.sha256(public).hexdigest(),
        }
        target = dest / version
        if target.exists():
            if any(
                not (target / f.name).is_file() or sha(target / f.name) != sha(f)
                for f in output.iterdir()
            ):
                raise ValueError(
                    "Release already exists with different artifacts. Bump the CLI version."
                )
        else:
            output.rename(target)
        index = stage / "current.json"
        index.write_text(json.dumps(current, indent=2) + "\n")
        index.chmod(0o644)
        for artifact in target.iterdir():
            artifact.chmod(0o644)
        index.replace(dest / "current.json")
        print(json.dumps(current))
