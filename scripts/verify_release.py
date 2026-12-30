"""Fail closed unless a release tag matches the package version and signing key."""

from __future__ import annotations

import os
import subprocess
import tempfile
import tomllib
from pathlib import Path

FINGERPRINT = "SHA256:9nn6n/ESaUSqHp5rXqGsQ8JC/xzmLpacaAppN2etg/E"


def main() -> None:
    with Path("pyproject.toml").open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    expected_ref = f"refs/tags/v{version}"
    if os.environ.get("GITHUB_REF") != expected_ref:
        raise SystemExit(f"Publishing requires tag v{version}.")
    tag = f"v{version}"
    if git("cat-file", "-t", expected_ref).strip() != "tag":
        raise SystemExit("Release tag must be annotated and signed.")
    if git("rev-parse", f"{expected_ref}^{{commit}}").strip() != git("rev-parse", "HEAD").strip():
        raise SystemExit("Release tag must point to the checked-out commit.")
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", "HEAD", "refs/remotes/origin/main"], check=True
    )
    release_key = Path("docs/release-signing-key.pub")
    fingerprint = subprocess.check_output(
        ["ssh-keygen", "-lf", str(release_key)], text=True
    ).split()
    if FINGERPRINT not in fingerprint:
        raise SystemExit("Release signing key does not match the known fingerprint.")
    with tempfile.TemporaryDirectory() as tmp:
        allowed = Path(tmp) / "allowed_signers"
        allowed.write_text(
            f"aiosellers-release {release_key.read_text().strip()}\n", encoding="utf-8"
        )
        subprocess.run(
            ["git", "-c", f"gpg.ssh.allowedSignersFile={allowed}", "verify-tag", tag], check=True
        )


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True)


if __name__ == "__main__":
    main()
