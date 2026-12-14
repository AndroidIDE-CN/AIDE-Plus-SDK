#!/usr/bin/env bash
set -euo pipefail

kind="${1:?usage: publish-release.sh build-tools|platform-tools VERSION}"
version="${2:?usage: publish-release.sh build-tools|platform-tools VERSION}"
tag="${kind}-${version}"
archive="out/${kind}-${version}-aarch64-linux-android.tar.xz"
notes="out/release-notes.md"
source_lock="out/sources-lock-${kind}-${version}.json"
repository="AndroidIDE-CN/AIDE-Plus-SDK"

[[ -s "${archive}" && -s "${notes}" && -s "${source_lock}" ]]
if gh release view "${tag}" --repo "${repository}" >/dev/null 2>&1; then
    gh release upload "${tag}" "${archive}" "${source_lock}" --repo "${repository}" --clobber
    gh release edit "${tag}" --repo "${repository}" --title "${kind} ${version}" --notes-file "${notes}"
else
    gh release create "${tag}" "${archive}" "${source_lock}" \
        --repo "${repository}" \
        --title "${kind} ${version}" \
        --notes-file "${notes}"
fi
