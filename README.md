# AIDE-Plus-SDK

[中文](README.zh-CN.md)

This repository provides Android SDK `build-tools` and `platform-tools` that can run on arm64 Android for AIDE+. Each component uses its own official Google SDK version, Release tag and index entry. Release assets are `.tar.xz` archives with one archive root and the `android-sdk/` layout used by AIDE+.

## Build sources

- Native tools are built from the AOSP release tag in the same major with the nearest source template; ties select the newer AOSP tag. Android 8 and newer use CMake definitions from [lzhiyong/android-sdk-tools](https://github.com/lzhiyong/android-sdk-tools), retained under Apache-2.0. Android 5–7 use the minimal CMake definitions written in this repository's `packager/legacy/` to add a cross-build entry point to sources that originally used Android.mk. Tool sources always come from AOSP. Homu scripts and output archives are not copied.
- Java files in `build-tools` (`d8`, `apksigner`, `lib/*.jar`, `core-lambda-stubs.jar`, and related files) come from Google's official Linux ZIP. The packager checks the file size and SHA-1 against Google's `repository2-3.xml`, and checks the ZIP's `source.properties` against the official version.
- `platform-tools` is released separately with its own official component version: the last stable version from each major, starting with the earliest major that has an AOSP source tag. It uses the same nearest-template rule as `build-tools`.
- `cmdline-tools` are not repackaged. Section 3.4 of Google's [Android SDK Terms and Conditions](https://developer.android.com/studio/terms) restricts redistribution of the SDK and its parts. Section 3.5 only delegates components actually licensed as open source to their individual licenses. The `sdkmanager` command-line tools are not licensed as open-source components, so this repository does not distribute them.

## AOSP version mapping

Official component versions and AOSP template versions are recorded separately. A template mismatch no longer places a version on hold: native tools use the nearest source in the same major.

Selection first restricts candidates to stable tags whose template major matches the official version, then minimizes the absolute minor difference and the absolute micro difference, in that order. Ties choose the numerically newer tag; component-specific platform-tools tags precede Android tags at the same distance. If a project lacks the selected tag, only tags in the same Android/component major no later than the requested tag can be selected. The source lock records every actual project tag and commit. Missing compatible tags or unusable recipes remain explicit build failures.

The package's `aide-source.json`, release `sources-lock-*.json`, release notes and index `source`/`upstream` describe the source actually used. The port adapter removes only standalone source-list entries absent from that tree and retains Bison/Flex generation rules. Missing required implementations still fail configuration or linking. See [RESULTS.md](RESULTS.md) for version-specific results and [index.json](index.json) for published packages.

On 2026-12-15 the official catalog contains 52 stable build-tools versions from `21.0.0`. Its newest stable versions are build-tools `37.0.0` and platform-tools `37.0.3`. Platform-tools `37.0.4` is on `channel-2` and is excluded. Discovery refreshes Google's metadata on each run; this date and count are not cutoffs.

## Directory differences from Homu packages

The file lists of HomuHomu833's nine matching `.tar.xz` archives were inspected. Each Homu archive places `android-sdk/build-tools/<version>`, `android-sdk/platform-tools` and `android-sdk/cmdline-tools` in one package; older archives also include `android-sdk/licenses`. This repository publishes by `kind`: a build-tools asset installs to `android-sdk/build-tools/<version>`, a platform-tools asset installs to `android-sdk/platform-tools`, and `companions` records their relationship. cmdline-tools are omitted.

Older Homu archives also include legacy linker and RenderScript files; the 37.0.0 archive lists only the six core native executables. Google's Build-tools 37.0.0 Linux package additionally contains `bcc_compat`, `llvm-rs-cc`, `lld` / `lld-bin/lld`, linker wrappers, LLVM/BCC/Clang libraries in `lib64`, and RenderScript ABI libraries. The packager rejects unresolved executable entries rather than copying host binaries as Android assets.

Homu listings were used only to compare directory structure and contents; its scripts and archives are not reused. The recent Homu 37.0.0 listing has 18 build-tools entries, 12 platform-tools entries, 293 cmdline-tools entries and 9 license entries. This repository separates the SDK components and omits cmdline-tools.

## Package format and checks

- Component tags are `build-tools-<version>` and `platform-tools-<version>`; asset names are `<kind>-<version>-aarch64-linux-android.tar.xz`.
- Install locations in each archive are `android-sdk/build-tools/<version>` or `android-sdk/platform-tools`; `source.properties` reports the official component version.
- Native executables target Android API 28. They must be AArch64 PIE files with interpreter `/system/bin/linker64`, and bionic dependencies must be available in the API 28 NDK sysroot.
- Archives are path-sorted with fixed timestamps and owners; each asset is limited to 2 GiB. Official inputs are checked by SHA-1, and Release assets publish a SHA-256.
- Smoke checks run on GitHub `ubuntu-24.04-arm` inside a `termux/termux-docker` image pinned by digest. Its Dockerfile links `/system` to its AOSP bionic userspace and provides `/system/bin/linker64`. It does not include Dalvik, so smoke checks cover native tools.

## `index.json` and AIDE+ integration

Stable index URL: <https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-SDK/main/index.json>

Entries include `id`, `kind`, `version`, `url`, `sha256`, `size`, `archiveRoot`, `minApi`, `expandedSize`, `source`, `upstream`, `build` and `companions`. A `companions` entry is a package ID such as `platform-tools-35.0.2`, not a synthetic build-tools version.

AIDE+ currently has `SdkPackageMerge` update platform-tools and cmdline-tools as directories attached to build-tools. Integration needs to add `companions` to `ToolchainPackage`, parse those IDs in `ToolchainCatalog`, and have `SdkPackageMerge` verify and unpack build-tools and platform-tools assets separately into the two SDK locations above. The platform-tools revision must come from its own entry's `version`, not from the build-tools tag or inferred `source.properties`. Since this repository does not publish cmdline-tools, AIDE+ must keep its existing source for that component or stop requiring it from this package.

## Workflows

`ci.yml` runs standard-library unit tests and index validation on pull requests and manual runs. `release.yml` builds and checks ELF files on x86_64 Ubuntu and runs smoke tests in a bionic container on ARM64 Ubuntu. Only then does it publish and regenerate `index.json` from public Releases. It can be dispatched manually for a single component version. `batch.yml` runs only on demand (there is no schedule); later manual runs continue the backlog. See [RESULTS.md](RESULTS.md) for actual results.

## Discovery, nearest source and manual backfill

`batch.yml` reads every stable `channel-0` Linux build-tools package in Google `repository2-3.xml` from `21.0.0` only when manually dispatched. It supplements platform-tools with the last stable release in each major version found in Google's release history. The default limit is six missing items (`limit` accepts 1–64), ordered newest first, with at most two concurrent builds. There is no schedule or automatic continuation; dispatch the workflow again to process more of the backlog.

Native tools are built from the AOSP tag in the same major whose source template is nearest to the official version; ties choose the newer tag. The selected tag, template, project commits, native inventory and exclusions are stored in `aide-source.json`, the source lock, the index `source`, and release notes. Java tools remain from the SHA-1 verified Google Linux ZIP. A build-tools companion is a published stable platform-tools entry from the same major where available, otherwise the newest published stable entry, with the fallback explained in index source text and release notes. The App installs that companion separately into `android-sdk/platform-tools`.

Failure records, the 24-hour delay, the three-attempt default and `build-failure` issues are processed only during manual workflow runs. Fix one version and manually rerun `release.yml`, or set `retry_failed` in `batch.yml`. To retry only selected packages, set `only` to comma-separated package IDs (for example, `build-tools-33.0.3,platform-tools-32.0.0`) and set `limit` high enough. Existing attempt counts are preserved. Successful publication clears the record and closes the issue.

| Build-tools versions | Native tools |
|---|---|
| 21.x | `aapt`, `aidl`, `dexdump`, `zipalign`; no `aapt2` or `split-select` |
| 22.x–25.x | `aapt`, `aidl`, `dexdump`, `split-select`, `zipalign`; no `aapt2` |
| 26.x onward | The preceding tools plus `aapt2` |

Smoke tests follow each package inventory: resource compile/link with aapt/aapt2, Java generation with aidl, zipalign, and DEX generation with D8 or DX; dexdump runs from 26 onward.

## License

Repository packaging code is MIT-licensed. Packages retain each upstream component's licenses and notices. This repository's MIT license does not grant redistribution rights for proprietary parts of the Google Android SDK.
