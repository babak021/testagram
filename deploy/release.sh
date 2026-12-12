#!/usr/bin/env bash
# Maintainer only: sign a release.   deploy/release.sh vX.Y.Z [signing-key]
# The tag message carries the SHA-256 of the exact file tree; deploy/update.py and install.sh recompute and verify it.
set -euo pipefail
TAG=${1:?usage: deploy/release.sh vX.Y.Z [key]}; KEY=${2:-$HOME/.ssh/direct_release}
[[ $TAG =~ ^v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$ ]] || { echo "tag must be vX.Y.Z" >&2; exit 2; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
[ "v$(tr -d ' \n' <VERSION)" = "$TAG" ] || { echo "VERSION file must say ${TAG#v}" >&2; exit 2; }
[ -z "$(git status --porcelain)" ] || { echo "working tree is not clean" >&2; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
git archive HEAD | tar -x -C "$T"
SUM=$(python3 deploy/update.py digest "$T")
git -c gpg.format=ssh -c user.signingkey="$KEY" tag -s "$TAG" -m "Direct Panel $TAG" -m "sha256: $SUM"
git -c gpg.format=ssh -c gpg.ssh.allowedSignersFile=deploy/allowed_signers verify-tag "$TAG"
echo "signed $TAG  sha256 $SUM   push with: git push origin $TAG"
