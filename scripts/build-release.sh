#!/usr/bin/env bash
set -euo pipefail

kind="${1:?usage: build-release.sh build-tools|platform-tools VERSION}"
version="${2:?usage: build-release.sh build-tools|platform-tools VERSION}"
[[ $kind =~ ^(platform|build)-tools$ && $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
task_root="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/aide-plus-sdk-${kind}-${version}"
cache="${task_root}/downloads"
sdk="${task_root}/sdk"
native_work="${task_root}/native"
mkdir -p "${cache}" "${task_root}"

python3 -m packager.sdk --root "${sdk}" --cache "${cache}"
export ANDROID_HOME="${sdk}"
export ANDROID_NDK_HOME="${sdk}/ndk/29.0.14206865"
export SOURCE_DATE_EPOCH=0 TZ=UTC LC_ALL=C.UTF-8
scripts/build-native.sh "${kind}" "${version}" "${native_work}"
bin=''
for candidate in \
    "${native_work}/target/bin/${kind}" \
    "${native_work}/target/bin" \
    "${native_work}/target/src/jsoncpp/bin"; do
    [[ -d "$candidate" ]] || continue
    if python3 - "${native_work}/commits.json" "$candidate" <<'PY'
import json
from pathlib import Path
import sys
lock = json.loads(Path(sys.argv[1]).read_text())
root = Path(sys.argv[2])
raise SystemExit(0 if all((root / name).is_file() for name in lock['native']) else 1)
PY
    then
        bin="$candidate"
        break
    fi
done
[[ -n "$bin" ]] || { echo "native executables not found in ${native_work}/target" >&2; exit 1; }

python3 -m packager.build \
    --kind "${kind}" \
    --version "${version}" \
    --source-lock "${native_work}/commits.json" \
    --native "$bin" \
    --source-tree "${native_work}/port/src" \
    --out "${task_root}/out"

archive="${task_root}/out/${kind}-${version}-aarch64-linux-android.tar.xz"
unpacked="${task_root}/unpacked"
python3 -m packager verify "${archive}" --unpack "${unpacked}"
if [[ "${kind}" == "build-tools" ]]; then
    executable_root="${unpacked}/${kind}-${version}/android-sdk/build-tools/${version}"
else
    executable_root="${unpacked}/${kind}-${version}/android-sdk/platform-tools"
fi
python3 -m packager check-elf "${executable_root}" \
    --min-api 28 \
    --sysroot "${ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/linux-x86_64/sysroot"

python3 -m packager.release_metadata \
    --kind "${kind}" \
    --version "${version}" \
    --archive "${archive}" \
    --package-root "${unpacked}/${kind}-${version}" \
    --source-lock "${native_work}/commits.json" \
    --out "${task_root}/out"
mkdir -p out
cp "${task_root}/out/"* out/
sha256sum "out/${kind}-${version}-aarch64-linux-android.tar.xz"
