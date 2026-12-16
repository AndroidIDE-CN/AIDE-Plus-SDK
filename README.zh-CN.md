# AIDE-Plus-SDK

[English](README.md)

为 AIDE+ 提供可在 arm64 Android 上运行的 SDK `build-tools` 与 `platform-tools`。每种组件使用自己的 Google SDK 官方版本号、Release tag 和索引条目；Release 资产为 `.tar.xz`，内部包含单一归档根目录及 AIDE+ 使用的 `android-sdk/` 路径。

## 构建来源

- AOSP 原生工具从同大版本内模板版本最接近的 Android 发布标签及各项目提交构建；差距相同则取较新的 AOSP 标签。Android 8 及更新版本使用 [lzhiyong/android-sdk-tools](https://github.com/lzhiyong/android-sdk-tools) 的 CMake 构建定义，按 Apache-2.0 许可保留其声明；Android 5–7 使用本仓库 `packager/legacy/` 下自写的最小 CMake 定义，为原来只有 Android.mk 的源码补上交叉构建入口。工具源码始终来自 AOSP。没有复制 Homu 的打包脚本或产物。
- `build-tools` 的 Java 文件（`d8`、`apksigner`、`lib/*.jar`、`core-lambda-stubs.jar` 等）来自 Google Linux 官方 ZIP。下载前按 Google `repository2-3.xml` 核对文件大小和 SHA-1，归档内 `source.properties` 还必须与官方版本一致。
- `platform-tools` 单独按官方版本发布；从能找到 AOSP 源码标签的大版本开始，每个大版本发布最后一个稳定版。它与 `build-tools` 使用相同的就近模板规则。
- `cmdline-tools` 不重打包。Google《Android SDK Terms and Conditions》第 3.4 节限制 SDK 及其部分的再分发；第 3.5 节只将真正按开源许可证发布的组件交给各自许可证。`sdkmanager` 命令行工具本身不作为开源组件授权，因此本仓库不分发它。

## AOSP 版本对应

官方组件版本与 AOSP 模板版本分别记录。即使小版本不同也按就近源码规则构建，不再因模板与官方版本不完全相同而 `hold`。

选择顺序是：仅保留模板大版本等于官方大版本的稳定标签，依次比较 minor 差的绝对值、micro 差的绝对值，差距相同则取数值较新的发布标签。同系列 platform-tools 标签与 Android 标签距离相同时优先组件标签。子项目缺少该标签时，仅考虑同一 Android/组件大版本内不晚于目标的最近标签；实际子项目标签和提交逐项写入 source lock。没有兼容标签或构建配方不适用时保留具体失败原因，不发布未通过检查的包。

每个包的 `aide-source.json`、Release 的 `sources-lock-*.json`、Release 说明和索引 `source`/`upstream` 报告实际来源。旧标签和当前 CMake port 的文件列表有差异时，构建器仅过滤不存在的独立源码列表项，保留 Bison/Flex 等生成规则；必需实现缺失仍由配置或链接失败拦截。实际逐版本状态、AOSP 标签与模板见 [RESULTS.md](RESULTS.md)，发布状态以 [index.json](index.json) 为准。

截至 2026-12-15，本次官方目录发现 52 个 `21.0.0` 起的 build-tools 正式版；最新为 build-tools `37.0.0`、platform-tools `37.0.3`。Platform-tools `37.0.4` 属于 `channel-2`，不纳入稳定版队列。发现过程每次重新读取 Google 元数据，不以这个日期或数量作为截止条件。

## 与 Homu 包的目录差异

检查了 HomuHomu833 的九个同版本 `.tar.xz` 文件清单。Homu 每个压缩包把 `android-sdk/build-tools/<版本>`、`android-sdk/platform-tools` 和 `android-sdk/cmdline-tools` 一起放入一个包；旧包还带 `android-sdk/licenses`。本仓库按 kind 分开发布：build-tools 资产只安装到 `android-sdk/build-tools/<版本>`，platform-tools 资产只安装到 `android-sdk/platform-tools`，配套关系通过 `companions` 保存。cmdline-tools 不分发。

较早的 Homu 包还含旧 linker 与 RenderScript 文件；37.0.0 的 Homu 清单只列六个核心原生工具。Google Build-tools 37.0.0 Linux 包另有 `bcc_compat`、`llvm-rs-cc`、`lld` / `lld-bin/lld`、各架构 linker wrapper、`lib64` LLVM/BCC/Clang 库及 RenderScript ABI 库。打包器会拒绝未处理的可执行文件，不将它们作为 Android 宿主二进制发布。

Homu 清单仅用于对比目录结构和内容；没有复用其脚本或归档。近年 Homu 37.0.0 清单包含 build-tools 18 项、platform-tools 12 项、cmdline-tools 293 项和 licenses 9 项；本仓库拆成独立组件包并省略 cmdline-tools。

## 包格式与校验

- 组件 tag：`build-tools-<版本>`、`platform-tools-<版本>`；资产名为 `<kind>-<版本>-aarch64-linux-android.tar.xz`。
- 归档内安装位置：`android-sdk/build-tools/<版本>` 或 `android-sdk/platform-tools`，`source.properties` 使用官方版本。
- 原生可执行文件以 Android API 28 为最低级别，要求 aarch64、PIE、解释器 `/system/bin/linker64`，并只允许 API 28 NDK sysroot 中存在的 bionic 依赖符号。
- 归档按路径排序，固定时间戳与所有者；每个资产限制在 2 GiB 以内。官方输入必须通过 SHA-1 校验，发布资产提供 SHA-256。
- 冒烟在 GitHub `ubuntu-24.04-arm` 上通过固定 digest 的 `termux/termux-docker` 运行。该镜像的 Dockerfile 将 `/system` 指向其 AOSP bionic 用户空间，提供 `/system/bin/linker64`；不包含 Dalvik，因此冒烟验证的是原生工具。

## `index.json` 与 AIDE+ 接入

索引稳定地址：<https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-SDK/main/index.json>

索引条目包含 `id`、`kind`、`version`、`url`、`sha256`、`size`、`archiveRoot`、`minApi`、`expandedSize`、`source`、`upstream`、`build` 和 `companions`。`companions` 使用包 ID，例如 `platform-tools-35.0.2`，不是 build-tools 的伪版本号。

AIDE+ 目前由 `SdkPackageMerge` 把 platform-tools 与 cmdline-tools 当作 build-tools 的附带目录升级。接入本仓库时，AIDE+ 需要在 `ToolchainPackage` 增加 `companions`，由 `ToolchainCatalog` 解析这些 ID；`SdkPackageMerge` 分别校验和解包 build-tools 与 platform-tools 资产，再把它们安装到上述两个 SDK 目录。platform-tools 的更新版本应取自身条目的 `version`，不再从 build-tools tag 或 `source.properties` 推断。由于本仓库不收 cmdline-tools，AIDE+ 还需保留它原有来源或取消将其作为本仓库包的要求。

## 工作流

`ci.yml` 在 PR 和手动运行时执行标准库单测及索引校验。`release.yml` 在 x86_64 Ubuntu 上构建并检查 ELF，在 ARM64 Ubuntu 的 bionic 容器中冒烟；全部通过后才发布，并从所有公开 Release 重建 `index.json`。它支持手动指定单个组件版本。`batch.yml` 只在手动运行时执行（不设定时任务），积压在之后的手动运行中继续处理。详细结果见 [RESULTS.md](RESULTS.md)。

## 版本发现、就近源码和手动回填

- `batch.yml` 只在手动运行时读取 Google `repository2-3.xml` 的 `channel-0` 正式 Linux 包，发现 `21.0.0` 起的全部 build-tools 版本；platform-tools 补充 Google 官方修订历史中每个大版本的最后一个正式版。默认最多 6 个版本（`limit` 可设 1–64），构建并发上限为 2。工作流不设定时任务，也不会自动接力；有积压时再次手动运行。
- 原生工具自动选择同一大版本内模板版本距离官方版本最近的 AOSP 标签；距离相同时取较新的标签。标签、模板、项目提交、原生工具列表和排除项写入 `aide-source.json`、Release source lock、索引 `source` 和 Release 说明。Java 工具仍从 Google Linux ZIP 取出并校验 SHA-1。
- build-tools 的 companion 是索引中同大版本已发布的 platform-tools；没有同时代条目时选择已发布的最新稳定版并在索引中如实记录。
- 失败记录、24 小时间隔、最多 3 次的普通重试和 `build-failure` issue 都只会在手动运行时处理。修复后可手动重跑单版本 `release.yml`；或运行 `batch.yml` 并启用 `retry_failed`。要只重跑指定包，可设置 `only` 为逗号分隔的包 ID（例如 `build-tools-33.0.3,platform-tools-32.0.0`），并将 `limit` 设为足够大的值。此方式保留每版原有尝试次数。成功发布会清除记录并关闭 issue。

### 原生工具清单

| build-tools 版本 | AOSP 构建的原生工具 |
|---|---|
| 21.x | `aapt`、`aidl`、`dexdump`、`zipalign`；没有 `aapt2`、`split-select` |
| 22.x–25.x | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign`；没有 `aapt2` |
| 26.x 及以后 | 上述工具加 `aapt2` |

冒烟会按包内清单测试：aapt/aapt2 资源编译和链接、aidl Java 生成、zipalign；有 D8 或 DX 时生成 DEX，26 起另外运行 dexdump。不存在的旧工具不会被伪造。

## 许可

仓库打包代码使用 MIT。包内各上游组件保留其许可证和 NOTICE。Google Android SDK 的专有部分不因本仓库的 MIT 许可而获得再分发授权。
