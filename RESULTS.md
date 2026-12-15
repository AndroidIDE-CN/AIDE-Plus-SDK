# AIDE-Plus-SDK 就近源码回填结果（2026-12-15）

已发布并进入索引：**30/52 个目标 build-tools**、**8 个 platform-tools**（包含保留的旧修订）。尚未发布 build-tools 22 个、目标 platform-tools 8 个。下表逐版列出状态，未通过构建或冒烟的版本没有进入索引。

用户于 2026-12-15 更新要求：Actions 只在需要时手动启动。`1286fd8` 已合入并保留；release/batch 没有 schedule，CI 只在 pull_request 和 workflow_dispatch 运行，没有 push、workflow_run、成功后再 dispatch 或其它自动接力。发现、选源码、失败计数、issue 处理仍由一次手动运行内部完成，运行结束即停止。

## 本次恢复、修改与提交

- 恢复时先完整读取共同要求，执行 `git fetch origin`；`local/20261215-backfill` 与 `origin/main` 同为 `1286fd87d4fb81027989f1860cae260725d1fef6`，保留并继续原有 `packager/native.py`、`tests/test_packager.py` 未提交改动，没有 reset/stash/clean。此次继续前再次 fetch，分支仍与 origin/main 相同。
- 修复提交 `57acd2808be34cd529cfa0efd15af1eaa97bfad8` 已 push 到 `main`：native.py 处理旧 Protobuf comparator/JavaMicroGenerator、可选 Abseil、旧 API 依赖裁剪、mkbootimg 来源及 build-tools 的 libincfs target；batch.py/batch.yml 增加手动 `only` 精确包清单；两个 README 明确手动运行、重试条件；测试补充上述逻辑。
- 中断前的工作已在 main：`77d60a0` 实现官方范围发现、就近模板、失败记录/issue；`720928e`、`c08caa4`、`55ca272` 补旧源码 CMake 入口；`b4af215` 加显式人工重试；`ad7a511`、`669783e`、`c5e8177`、`d379892` 等继续适配源树。主要文件为 `sources.json`、`packager/sources.py`、`upstream.py`、`native.py`、`legacy/`、`batch.py`、`failures.py`、`build.py`、`smoke.py`、`index.py`、`release_metadata.py`、工作流和测试；本次保留并接着使用。
- 本次成功发布的索引提交：`211db02`（33.0.3）、`6f96837` / `2dab962` / `d1bca0e`（其余 33.x）；失败状态已由 Actions 更新到 `af098a7`。本报告及两个 README 的补充说明也提交到 main。
- `0d77734` 适配旧 platform-tools 的 AOSP 源码布局：按 kind 保留 fastboot 所需 AVB、裁剪旧 API 不适用的 incfs/Abseil 引用、调整旧 adb/crypto CMake 入口、修正 BoringSSL fipsmodule 警告选项，补入 libbase/libusb 实际源码及旧 bionic 的页大小/属性适配；`cbc1e97` 修复 `scripts/build-release.sh` 在 `target/src/jsoncpp/bin` 查找旧 port 原生工具。platform-tools 29.0.6 后续重试成功并发布，索引更新为 `c658109`，清除失败状态的提交为 `f2cc7d7`。
- 未改 AIDE+ App 或其它仓库。没有复制 Homu 脚本或产物；保留 lzhiyong port Apache-2.0 声明、自写 Android.mk 旧源码的 CMake 入口和 AOSP 许可证。
- 本报告写入仓库内 `D:\AndroidStudio\AIDE-Plus-SDK\RESULTS.md`。缓存、源码与本地包留在已忽略的 `.work/`。本报告的提交和 push 状态见末尾。

## 版本范围与来源规则

1. 每次手动运行重新读取 Google `repository2-3.xml`，只取 channel-0、无 preview 的 Linux 正式 build-tools，从 21.0.0 起全部补丁版；当前快照 52 个，最新 37.0.0。以范围发现新版本，不维护逐版手写清单。
2. build-tools 原生源码限制为模板大版本等于官方大版本的 AOSP 标签；先最小化 minor 差的绝对值，再最小化 micro 差的绝对值；相等取数值较新的标签。platform-tools 同距离时优先组件标签。子项目缺标签时使用同一 Android/组件大版本内不晚于目标的最近标签；组件标签不存在时允许映射到同 SDK API 的 Android 发布标签，仍记录实际标签和提交，不跨 API 大版本借源码。
3. 官方版本与模板版本分开记录；`sources.json` 不再有 hold。Java/d8/dx/apksigner/JAR/core-lambda-stubs 等从该官方版本 Linux ZIP 取得，校验 Google SHA-1、大小和 source.properties；原生来自 source lock 记录的 AOSP。
4. platform-tools 按 Google 稳定修订历史选每个大版本的最后一个正式版；能发现的源码模板从 24 起尝试，覆盖目标 28 起。当前最新正式 37.0.3；37.0.4 是 channel-2，未入队。29.0.6 重试成功，24–28、30–32 仍未发布。
5. 包内 aide-source.json、Release sources-lock、说明和 index source/upstream 记录“原生工具由 <实际标签> 构建”、模板、项目提交、工具及排除清单。已有可用 Release 保留，未因一次重建失败删除。
6. build-tools companions 恰好一个，优先同大版本已发布稳定 platform-tools，否则已发布的最新稳定版；索引生成时重新验证引用，fallback 写入 source。App 解析 companion 并安装到 android-sdk/platform-tools 的改动属于 App 仓库，本次未跨仓库实施。

## Actions 实际结论与额度控制

- 恢复前已启动的原批次 [49562672519](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519)，35 个版本全部 build 失败，smoke/publish 被跳过，失败记录 job 完成；该批次已于 2026-12-15 14:59:34 UTC 结束。
- 恢复后先本地复现、修复并验证一个版本，再仅对原批中的 33.x 做四次单版本 release 手动重试；没有启动后续整批，没有重跑整批试错。随后按用户指示只处理原批剩余的 platform-tools 29.0.6：先本地复现旧工具输出目录问题，首次单版本云端重试 `49621913591` 在构建结束后因打包器只查 `target/bin` 而失败；修复查找路径后单版本重试 `49625191719` 成功。没有启动其它版本。
- [49590214911](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49590214911)：success；build=success、smoke=success、publish=success、record=success、issues=success。
- [49592372817](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592372817)：success；build=success、smoke=success、publish=success、record=success、issues=success。
- [49592389328](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592389328)：success；build=success、smoke=success、publish=success、record=success、issues=success。
- [49592396748](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592396748)：success；build=success、smoke=success、publish=success、record=success、issues=success。
- [49621913591](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49621913591)：首次 platform-tools 29.0.6 单版重试；CMake 构建完成，但打包器只查 `target/bin`，没有找到位于 `target/src/jsoncpp/bin` 的 adb，build 失败，smoke/publish 跳过，失败状态被记录。
- [49625191719](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49625191719)：修复后的 platform-tools 29.0.6 单版重试；build、ELF、ARM64 bionic smoke、publish、record、issues 均成功。Release 和索引收录完成，失败记录清除，issue [#22](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/issues/22) 关闭。

早期回填已有成功发布记录：[49441853977](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49441853977)、[49452164635](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49452164635)、[49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553)、[49531916504](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49531916504)。这些 batch 总结可能是 failure，逐版以其 publish job / Release / 索引为准。

## 全部 build-tools 逐版本状态及原生工具

工具列为每个官方 SHA-1 校验 ZIP 经过 core-profile 审计后的原生清单：已发布行是包内必需工具；未发布行是目标清单，尚不能下载。**21–25 均无 aapt2；21.x 也无 split-select。**

| 官方版本 | 状态 / 证据 | AOSP 标签 / 模板或失败原因 | 原生工具 |
|---|---|---|---|
| 21.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.0.0) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 21.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 21.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.0.2) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 21.1.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.1.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 21.1.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.1.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 21.1.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.1.2) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.0.2_r3` / `21.0.2` | `aapt`、`aidl`、`dexdump`、`zipalign` |
| 22.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-22.0.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.1.1_r28` / `22.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 22.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-22.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-5.1.1_r28` / `22.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 23.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-23.0.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-6.0.0_r26` / `23.0.1` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 23.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-23.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-6.0.0_r26` / `23.0.1` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 23.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-23.0.2) · [49531916504](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49531916504) | `android-6.0.1_r81` / `23.0.2` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 23.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-23.0.3) · [49531916504](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49531916504) | `android-6.0.1_r81` / `23.0.2` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 24.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-24.0.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.0.0_r36` / `24.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 24.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-24.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.0.0_r36` / `24.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 24.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-24.0.2) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.0.0_r36` / `24.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 24.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-24.0.3) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.0.0_r36` / `24.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 25.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-25.0.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.1.2_r39` / `25.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 25.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-25.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.1.2_r39` / `25.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 25.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-25.0.2) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.1.2_r39` / `25.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 25.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-25.0.3) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-7.1.2_r39` / `25.0.0` | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 26.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152619300311) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 26.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152618564235) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 26.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152617970452) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 26.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152616942973) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 27.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152616376410) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 27.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152616314332) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 27.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152615405636) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 27.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152615016055) | 旧 Protobuf comparator 非 const：`comparison object must be invocable as const`；已修 host 兼容入口，尚未验证完整本版配方 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 28.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152614653640) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 28.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152614411890) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 28.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152614122821) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 28.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152613112034) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 29.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152612845482) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 29.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152612596785) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 29.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152612408397) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 29.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152612150941) | host protoc 链接缺 JavaMicroGenerator（`collect2: error: ld returned 1 exit status`）；Android 10 代表源码已修并通过 .proto 生成，完整包仍待验证 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 30.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152611098664) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 30.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152610636826) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 30.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152610406240) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 30.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152610239748) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 31.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152608379152) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 32.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152608278432) | 对不存在的 `abseil-cpp/CMakeLists.txt` 无条件读写；已修可选依赖分支，本版完整构建/冒烟尚未重试 | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 33.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-33.0.0) · [49592372817](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592372817) | `android-13.0.0_r31` / `33.0.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 33.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-33.0.1) · [49592389328](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592389328) | `android-13.0.0_r48` / `33.0.1` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 33.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-33.0.2) · [49592396748](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49592396748) | `android-13.0.0_r84` / `33.0.2` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 33.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-33.0.3) · [49590214911](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49590214911) | `android-13.0.0_r84` / `33.0.2` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 34.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-34.0.0) | `android-14.0.0_r45` / `34.0.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 35.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-35.0.0) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-15.0.0_r31` / `35.0.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 35.0.1 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-35.0.1) · [49519650553](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49519650553) | `android-15.0.0_r31` / `35.0.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 36.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-36.0.0) | `android-16.0.0_r3` / `36.0.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 36.1.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-36.1.0) | `android-16.0.0_r4` / `36.1.0` | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |
| 37.0.0 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-37.0.0) | `android-17.0.0_r1` / `37.0.0`（旧锁未显式保存 template；已核锁中标签对应的 AOSP 模板） | `aapt`、`aapt2`、`aidl`、`dexdump`、`split-select`、`zipalign` |

## Platform-tools 每大版本最后一个正式版

| 官方版本 | 状态 / 证据 | 来源或失败原因 |
|---|---|---|
| 24.0.4 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152620252883) | 源码获取失败：zstd 无 `android-7.0.0_r36`（git exit 128）；已增加 API<30 裁剪，旧平台完整配方仍待验证 |
| 25.0.5 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152619590057) | 源码获取失败：`android-7.1.2_r39` 在依赖项目中不存在；已裁剪部分不适用依赖，完整配方仍待验证 |
| 26.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152617794595) | 源码获取失败：依赖无 `android-8.0.0_r51`；已裁剪旧 API 不使用的 zstd，完整配方仍待验证 |
| 27.0.1 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152616281008) | 源码获取失败：依赖无 `android-8.1.0_r81`；已裁剪旧 API 不使用的 zstd，完整配方仍待验证 |
| 28.0.2 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152614113566) | 源码获取失败：依赖无 `android-9.0.0_r61`；已裁剪旧 API 不使用的 zstd，完整配方仍待验证 |
| 29.0.6 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-29.0.6) · [49625191719](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49625191719) | 原生工具由 `platform-tools-29.0.6` 构建（AOSP 模板 29.0.6；AVB 来自 `platform-tools-29.0.6` 标签） |
| 30.0.5 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152608952238) | 对缺失的 `abseil-cpp/CMakeLists.txt` 读写；修复已提交，完整平台包仍待验证 |
| 31.0.3 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152608340952) | 旧 BoringSSL `bn/generic.c:597` 的 `-Werror,-Warray-parameter`；已补 fipsmodule 编译 target 的旧源码选项，并在 29.0.6 验证，31.0.3 的完整平台包仍待验证 |
| 32.0.0 | 未发布，失败已记录 · [build job](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49562672519/job/152606454288) | fastboot 的 `bootimg_utils.h:31` 找不到 `bootimg.h`；已恢复 mkbootimg 项目、旧 core alias 和平台 AVB 来源，32.0.0 的完整平台包仍待验证 |
| 33.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-33.0.3) | 原生工具由 platform-tools-33.0.3 构建（AOSP 模板 33.0.3） |
| 34.0.5 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-34.0.5) | 原生工具由 `platform-tools-34.0.5` 构建（AOSP 模板 34.0.5；已核 Release source lock 标签对应的 AOSP 模板） |
| 35.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-35.0.2) | 原生工具由 `platform-tools-35.0.2` 构建（AOSP 模板 35.0.2；已核 Release source lock 标签对应的 AOSP 模板） |
| 36.0.2 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-36.0.2) · [49441853977](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49441853977) | 原生工具由 android-16.0.0_r4 构建（AOSP 模板 36.0.1） |
| 37.0.3 | 已发布，ELF / ARM64 bionic smoke 通过 · [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-37.0.3) | 原生工具由 android-17.0.0_r1 构建（AOSP 模板 37.0.0） |

另外保留已发布可用的 platform-tools 36.0.1（`android-16.0.0_r4` / 模板 `36.0.1`）、37.0.0（`android-17.0.0_r1` / 模板 `37.0.0`）；不删除旧修订。这些旧 Release 的 source lock 未设 template 字段，本次核验锁中实际标签后读取 `development/sdk/plat_tools_source.prop_template`，没有改写既有归档。平台包包含 adb、fastboot、sqlite3、etc1tool、hprof-conv、mke2fs、make_f2fs、make_f2fs_casefold。

## 验证记录（实际输出）

- `python -m unittest discover -s tests -v`：本次恢复后 34 项通过，`Ran 34 tests` / `OK`，exit 0。覆盖索引逐条约束、companions 必须已发布、官方原生/Java 清单、回填范围、同大版本就近选择、有限重试和手动筛选。
- `python -m packager check-index index.json`：索引校验输出 `index valid: 38 packages`，exit 0；每个 build-tools companion 均指向索引中已发布的稳定 platform-tools。报告编辑后的 `git diff --check` 通过，exit 0。
- Android 10 的 AOSP Protobuf 基线 host build 曾缺 JavaMicroGenerator 符号；应用 adapt_host_protobuf 后 host protoc 构建 exit 0。旧版 `protoc --version` 不受支持（`Missing value for flag: --version`，exit 1），改用同一产物实际编译 sample.proto，成功生成 C++ 与 Java，输出 `protoc C++ and Java generation: PASS`，exit 0。
- 本地 33.0.3：先构建失败，`ld.lld: error: unable to find library -llibincfs`；保留 target 后增量构建 exit 0。归档大小 33,961,436 bytes，SHA-256 `874d86b82e9d41fe56ab7b8b3226ad8a85e4df1f6c0897864f48def387498bf7`；`python3 -m packager check-elf ... --min-api 28 --sysroot ...` 输出 `ELF objects valid: 6`，exit 0。本地包路径 `D:\AndroidStudio\AIDE-Plus-SDK\.work\single33\out\build-tools-33.0.3-aarch64-linux-android.tar.xz`。这是本地构建哈希，公开 Release 哈希见下方表。
- 本地 WSL Docker 不可用，smoke exit 1：`The command docker could not be found in this WSL 2 distro.`；随后云端 49590214911 的原生 ARM64 bionic smoke 已成功，literal stdout：`passed: resource packaging, zipalign, aidl, DEX round trip`。没有省略或放宽发布门槛。
- 每版发布前均检查 aarch64 PIE、/system/bin/linker64 和 API 28 sysroot 符号；smoke 运行 aapt 资源打包、aapt2（26 起）编译/链接、aidl Java 生成、zipalign，D8/DX 生成 DEX。旧版本缺少的工具不测，21–25 的 dexdump 结构读回因现代 DEX 兼容性明确跳过；没有把该跳过写成 dexdump 通过。
- RenderScript llvm-rs-cc、bcc_compat、host LLVM/linker/共享库等按 core profile 排除，逐包 excluded 记录；没有提供替代 Android 可执行文件。
- platform-tools 29.0.6 的本地构建及归档校验通过；CI 输出 `ELF objects valid: 8`。ARM64 bionic smoke 实际执行 adb 1.0.41 / 29.0.6、fastboot 29.0.6 和 SQLite 内存往返（literal stdout `sqlite round trip: 42`），smoke job exit 0。资产大小 9,394,908 bytes，SHA-256 `ac4a8e7f185a8d32ddd15791fd9267f396996976731497e3a280309e31698697`。Release 说明、source lock 和索引记录原生工具来自 `platform-tools-29.0.6`，模板 `29.0.6`；AVB 项目提交 `40f4c3f33af1a658acdb5f36279e31ee0425edf6`。
- `bash -n scripts/build-release.sh` exit 0；只读运行 `python -m packager.batch --limit 64 --through 0 --retry-failed --only <下方全部30个ID>` exit 0，输出的 include 恰为 22 个 build-tools、8 个 platform-tools。本次仅验证待处理规划，没有 dispatch 这些版本。

## 已发布资产校验值与 companions

| 包 ID | 大小 bytes | SHA-256 | companion |
|---|---:|---|---|
| build-tools-21.0.0 | 4,158,880 | `a0dca301741600e3917b2294624f23ad96a7ce007e3d38d6669c2e59a1f160b5` | platform-tools-37.0.3 |
| build-tools-21.0.1 | 4,159,272 | `5e4ee254f58d3649e7b60bbb6fd5111293b4e5991f73e12cbd86b5ca75911c5a` | platform-tools-37.0.3 |
| build-tools-21.0.2 | 4,159,584 | `afcd357fc0e492fa2284fa7a5d61649dffd5fa2eb72060653fbd344697264b4b` | platform-tools-37.0.3 |
| build-tools-21.1.0 | 12,561,852 | `e2e9701122d400ca8b2a2da07ec3a8b6bb3b99a47b20a283d07b7ae46eec16f2` | platform-tools-37.0.3 |
| build-tools-21.1.1 | 12,559,868 | `f0331c0c2e1db986cbf4df40bca7aef6fa660eae83c5451cf23b3e5e84273f86` | platform-tools-37.0.3 |
| build-tools-21.1.2 | 12,555,284 | `d71da3f8e4891f62461645ea1be1512ba95e02812403be2e2f57a04e1d8b6526` | platform-tools-37.0.3 |
| build-tools-22.0.0 | 13,778,836 | `f588e4dec1361f702d18963c1af38dd02f2b8a80cb9574e78a7b8dfbde94558a` | platform-tools-37.0.3 |
| build-tools-22.0.1 | 13,778,500 | `6590d6639ea195220604b209c6083a9fbaa3feb7740092e3692527b67ddb4381` | platform-tools-37.0.3 |
| build-tools-23.0.0 | 14,872,896 | `ae86b8860c7ed46b266a3840856aa6d5151c4d31acbac1d6d048f523ba2c464a` | platform-tools-37.0.3 |
| build-tools-23.0.1 | 14,873,928 | `a8f0fdd952f8732cd420693dd4f2f5f82d6d8b171e28abd262c11f8c4a4b48da` | platform-tools-37.0.3 |
| build-tools-23.0.2 | 14,864,960 | `8ec8fe0fa153232552cb5e8f069d9763ddd26d1987128ddc9da6d747f4558651` | platform-tools-37.0.3 |
| build-tools-23.0.3 | 14,863,236 | `81c116114379f0b9d064d7a77e66a09947a60a8f062cba6119b8ff6160cc31ec` | platform-tools-37.0.3 |
| build-tools-24.0.0 | 21,381,392 | `e46b0f7f71661260974921104c32784218b75795902b5353d554c9624b4cc0aa` | platform-tools-37.0.3 |
| build-tools-24.0.1 | 21,381,088 | `4db0a274ae27cc7e6259fc3b0e94f67aedd3469f38261de4a335a7413570c828` | platform-tools-37.0.3 |
| build-tools-24.0.2 | 21,380,596 | `755c5f4e85416d18b5f1281c98b357d9005082203aa4febd02561740da9bbac2` | platform-tools-37.0.3 |
| build-tools-24.0.3 | 22,286,092 | `6b85e8c6211b5a572f5a5fff9e8df60cbf97a287a2dd881413e9bd24755dab8a` | platform-tools-37.0.3 |
| build-tools-25.0.0 | 22,355,408 | `9d553790d74244a30bb097132164eb60bf23a9c995d2c0b8cf76a4401529b192` | platform-tools-37.0.3 |
| build-tools-25.0.1 | 22,363,192 | `ae70c3db94c42343df2ffe8a89bb21973316b412badc41e6b919fe2002b5203f` | platform-tools-37.0.3 |
| build-tools-25.0.2 | 22,361,896 | `3a1afa5eea457e6302fbc0f3813ac68f76e3d15ebbbe4e3b01a066924944fc58` | platform-tools-37.0.3 |
| build-tools-25.0.3 | 23,070,316 | `34eed64459cbc61acd8c49f91e60df1b3cb1d6a0418a8702bc11f9dcd6a14c61` | platform-tools-37.0.3 |
| build-tools-33.0.0 | 33,958,648 | `f181a54ec27254e33fcd9a97f82bd48d047c7c16cacad5f4f5c0cc2339014ce7` | platform-tools-33.0.3 |
| build-tools-33.0.1 | 33,967,684 | `0b9293a0576eac5608c21c71fef91bdd5892409b8e93a78b684aba80de6a5575` | platform-tools-33.0.3 |
| build-tools-33.0.2 | 33,964,584 | `0b754df2310b41ac609bb4dd40273ded5ea094cd1d8209ca18f0f981564cadcf` | platform-tools-33.0.3 |
| build-tools-33.0.3 | 33,966,812 | `b32f6c01b86884c25747554afe14e7ac9a9d77aa019320c7e483e6319fe1a4b4` | platform-tools-33.0.3 |
| build-tools-34.0.0 | 38,164,652 | `8653f20b811d702f81211d87d94c4b48f884e5f1bf8003df36b71f4bad9b388d` | platform-tools-34.0.5 |
| build-tools-35.0.0 | 40,495,216 | `4853a9fb30af1a9291af22ca95b22617a31115048e300716d8a80fb540ec5363` | platform-tools-35.0.2 |
| build-tools-35.0.1 | 40,477,768 | `845bc9d1826f4b3949cb435d62da97d5a519321ca9c3f2c13b5f73c2df5297ed` | platform-tools-35.0.2 |
| build-tools-36.0.0 | 15,727,884 | `1971971d23898d04babe8f72957f1edaa3b9faa43186013c2abefd3a2825db40` | platform-tools-36.0.2 |
| build-tools-36.1.0 | 16,180,924 | `5c9bcdae24ee30071d2072c04326048b7c74f8baa90b451c7fed730164ecba18` | platform-tools-36.0.2 |
| build-tools-37.0.0 | 18,391,052 | `cd496738ff3d170bc8ba61e1a8fa3a3773d6ecbfe8c16fbc1fc39507a39ca671` | platform-tools-37.0.3 |
| platform-tools-33.0.3 | 16,607,752 | `e1f859ffa441f6e59354af71b80ca3ad4fd657b6404ed0be3b84c0b44559c1af` | — |
| platform-tools-34.0.5 | 18,003,048 | `432470e8e89f7899747ca9d37208a3aa41cd56304965956b08a0247818824c42` | — |
| platform-tools-35.0.2 | 18,238,120 | `a631845849e0956889db7dc69e988e1f3f9bec5f9b211a86f86d8a59973f1eac` | — |
| platform-tools-36.0.1 | 3,020,032 | `4ba63dedc565649b2b038731d22dd593103bd771332562d5560dd24f847339b0` | — |
| platform-tools-36.0.2 | 3,034,176 | `45b53fa658c0fccec3568e50c8e095c8c32cac813a66cd4b59c1cc6edb40f9fa` | — |
| platform-tools-37.0.0 | 3,169,324 | `d82a0e8bbbd199e3b2f3803361fbd943a7f29f3bef6b5324c32e5905aa4b6286` | — |
| platform-tools-37.0.3 | 3,169,084 | `d9f911fdda6593154b6a3f9b6e10f681d48aa2cc86867616e7b50d7c49278675` | — |
| platform-tools-29.0.6 | 9,394,908 | `ac4a8e7f185a8d32ddd15791fd9267f396996976731497e3a280309e31698697` | — |

## 手动继续的步骤与未完成项

原批的 35 项已全部有结论；33.x 的四次单版本重试和 platform-tools 29.0.6 重试均已结束。当前没有排队或运行中的 Actions，后续未派发。未发布 build-tools：`26.0.0`、`26.0.1`、`26.0.2`、`26.0.3`、`27.0.0`、`27.0.1`、`27.0.2`、`27.0.3`、`28.0.0`、`28.0.1`、`28.0.2`、`28.0.3`、`29.0.0`、`29.0.1`、`29.0.2`、`29.0.3`、`30.0.0`、`30.0.1`、`30.0.2`、`30.0.3`、`31.0.0`、`32.0.0`。未发布 platform-tools：`24.0.4`、`25.0.5`、`26.0.2`、`27.0.1`、`28.0.2`、`30.0.5`、`31.0.3`、`32.0.0`。

先在本地按失败原因修配方，选同系列一个版本完成构建/ELF，再用 release.yml 验证完整 ARM64 bionic 流程；单版通过后再手动选择同配方其余版本。不能把“修复已提交”视为这些剩余版本已能发布。

```powershell
# 单版本：kind 必须为 build-tools 或 platform-tools；version 使用表中的官方版本
gh workflow run release.yml --ref main -f kind=build-tools -f version=32.0.0
gh workflow run release.yml --ref main -f kind=platform-tools -f version=32.0.0
# 配方验证通过后，手动按明确清单重试；不会再自动派发下一批
gh workflow run batch.yml --ref main -f limit=64 -f through=0 -f retry_failed=true -f only=build-tools-32.0.0,platform-tools-32.0.0
# 用户希望处理新的最多 6 个未发布版本时才执行；已有超过 3 次失败的版本需先修复
gh workflow run batch.yml --ref main -f limit=6 -f through=0 -f retry_failed=false
```

本报告所列 30 个未发布 ID 如需一次明确重试，可在本地修好各组配方并完成单版本复现后，手动执行以下精确参数（本次未执行）：

```powershell
gh workflow run batch.yml --ref main -f limit=64 -f through=0 -f retry_failed=true -f only=build-tools-26.0.0,build-tools-26.0.1,build-tools-26.0.2,build-tools-26.0.3,build-tools-27.0.0,build-tools-27.0.1,build-tools-27.0.2,build-tools-27.0.3,build-tools-28.0.0,build-tools-28.0.1,build-tools-28.0.2,build-tools-28.0.3,build-tools-29.0.0,build-tools-29.0.1,build-tools-29.0.2,build-tools-29.0.3,build-tools-30.0.0,build-tools-30.0.1,build-tools-30.0.2,build-tools-30.0.3,build-tools-31.0.0,build-tools-32.0.0,platform-tools-24.0.4,platform-tools-25.0.5,platform-tools-26.0.2,platform-tools-27.0.1,platform-tools-28.0.2,platform-tools-30.0.5,platform-tools-31.0.3,platform-tools-32.0.0
```

`through=25` 只处理 build-tools 25 及以下；0 为完整目录。`only` 必须在这次按 limit 生成的待处理队列中，否则明确报错，避免无意扩大范围。普通手动批次只在距上次失败 ≥24h 且少于三次时重试；`retry_failed=true` 允许人工修复后立即重试，保留原次数。本轮六次以上是此前多次显式 retry_failed/单版手动操作的累计，并非后台自动无限重跑。

失败详情见 failed.json、上表 Actions build job 及 build-failure 标签的 issues。成功会清除失败记录并关闭对应 issue；例如 33.0.3 的 issue #5 已随成功运行关闭。已发布 37.0.0 后来的重建失败记录仍保留，现有可用资产及索引未删除。

后续重点：26–29 build-tools 完整原生配方和冒烟；30–32 build-tools 完整包验证；24–28、30–32 platform-tools 的旧项目/Android.mk 差异；31 的 BoringSSL fipsmodule 编译选项；32 的 mkbootimg/fastboot 完整链接。Google 出新版会在下次用户手动运行时自动发现、选最近源码；不会主动消耗 Actions 额度。

## 既有四角色副本的复核

复用中断前仓库内同一组四角色文件，没有向仓库/worktree 之外创建证据或回滚脚本。TARGET 为 `packager/native.py`，修改点是 `selected_source_projects` 及 `optional_project_reason`：platform-tools API 26+ 保留 AVB 源码，build-tools 不取该项目，API<26 说明 AVB 头文件不适用。测试输入为含 `src/avb`、`src/core` 的 manifest 记录。

同一命令对 BASELINE、MODIFIED、ROLLBACK 的 literal stdout / stderr / exit：BASELINE `{"build-tools": ["src/core"], "platform-tools": ["src/core"]}\n` / 空 / 0；MODIFIED `{"build-tools": ["src/core"], "platform-tools": ["src/avb", "src/core"]}\n` / 空 / 0；ROLLBACK 与 BASELINE 相同 / 空 / 0。回滚命令 stdout/stderr 为空、exit 0。基线 SHA-256 为 `8f381b7290cfb19e8326bdcd98bcf4abcc6231523eeacc950f4ee8d1364bc786`，修改版为 `dc0de907a1197f05562b40a515454473d720b1b123c7a0c1bd6e9d42f91b1aea`；回滚副本哈希与基线一致。重放 DIFF_FILE 后 MODIFIED_FILE 哈希恢复为修改版哈希，TARGET 未改动。

同一四角色副本另以一致 CMake fixture 检查 build-tools `libincfs` 目标：BASELINE、MODIFIED、ROLLBACK 三次 literal stdout 均为 `{"libincfsIncluded": true, "links": {"aapt.cmake": ["libincfs"], "aapt2.cmake": ["libincfs"], "split-select.cmake": ["libincfs"]}}\n`，stderr 为空、exit 均为 0；该行为在三份输入间不变。AVB 来源锁为 platform-tools-29.0.6，commit `40f4c3f33af1a658acdb5f36279e31ee0425edf6`。

四个绝对路径已重新打开：

- MODIFIED_FILE：`D:\AndroidStudio\AIDE-Plus-SDK\.work\verified-transaction\MODIFIED_FILE`
- DIFF_FILE：`D:\AndroidStudio\AIDE-Plus-SDK\.work\verified-transaction\DIFF_FILE`
- VERIFICATION.txt：`D:\AndroidStudio\AIDE-Plus-SDK\.work\verified-transaction\VERIFICATION.txt`
- ROLLBACK.sh：`D:\AndroidStudio\AIDE-Plus-SDK\.work\verified-transaction\ROLLBACK.sh`

## 最终提交与工作流状态

- 本轮实现与发布提交 `57acd28`、`0d77734`、`cbc1e97`、`c658109`、`f2cc7d7` 均已 push 到 `main`。本报告以 `docs: 汇总就近源码回填结果与手动续跑步骤` 提交；报告自身的提交哈希由 `git log -1 --format=%H -- RESULTS.md` 读取。
- 最终核对：CI 仅由 PR / workflow_dispatch 触发；release 与 batch 仅支持手动 workflow_dispatch（batch 内通过 workflow_call 调用 release）。无 schedule、push、workflow_run 或成功后的自动接力派发。
- 回填及报告工作完成后复查 GitHub Actions 的 queued/in_progress run；没有后续版本批次待启动。
