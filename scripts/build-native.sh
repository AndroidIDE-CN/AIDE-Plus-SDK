#!/usr/bin/env bash
set -euo pipefail
export SOURCE_DATE_EPOCH=0 TZ=UTC LC_ALL=C.UTF-8
export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$ANDROID_HOME/ndk/29.0.14206865}"
grep -Eq 'Pkg.Revision *= *29\.0\.14206865$' "$ANDROID_NDK_HOME/source.properties"
python3 -m packager.native "$@"
