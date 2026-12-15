# AIDE-Plus-SDK

[English](README.md)

为 AIDE+ 提供可在 arm64 Android 上运行的 SDK `build-tools` 与 `platform-tools`。每种组件使用自己的 Google SDK 官方版本号、Release tag 和索引条目；Release 资产为 `.tar.xz`，内部包含单一归档根目录及 AIDE+ 使用的 `android-sdk/` 路径。

## 构建来源

- AOSP 原生工具从同大版本内模板版本最接近的 Android 发布标签及各项目提交构建；差距相同则取较新的 AOSP 标签。Android 8 及更新版本使用 [lzhiyong/android-sdk-tools](https://github.com/lzhiyong/android-sdk-tools) 的 CMake 构建定义，按 Apache-2.0 许可保留其声明；Android 5–7 使用本仓库 `packager/legacy/` 下自写的最小 CMake 定义，为原来只有 Android.mk 的源码补上交叉构建入口。工具源码始终来自 AOSP。没有复制 Homu 的打包脚本或产物。
- `build-tools` 的 Java 文件（`d8`、`apksigner`、`lib/*.jar`、`core-lambda-stubs.jar` 等）来自 Google Linux 官方 ZIP。下载前按 Google `repository2-3.xml` 核对文件大小和 SHA-1，归档内 `source.properties` 还必须与官方版本一致。
- `platform-tools` 单独按官方版本发布；从能找到 AOSP 源码标签的大版本开始，每个大版本发布最后一个稳定版。它与 `build-tools` 使用相同的就近模板规则。
- `cmdline-tools` 不重打包。Google《Android SDK Terms and Conditions》第 3.4 节限制 SDK 及其部分的再分发；第 3.5 节只将真正按开源许可证发布的组件交给各自许可证。`sdkmanager` 命令行工具本身不作为开源组件授权，因此本仓库不分发它。

## AOSP 版本对应

下表的 `AOSP 模板版本` 是对应标签中 `development/sdk/*_source.prop_template` 的值；它描述源码发布状态，不替代 Google SDK 的官方组件版本。历史 Google patch 发布与 AOSP 标签之间会有小版本差异。

| 组件版本 | AOSP 标签 | AOSP 模板版本 | Build-tools 配套 platform-tools |
|---|---|---:|---:|
| build-tools 29.0.3 | `android-10.0.0_r47` | 29.0.2 | 29.0.6 |
| build-tools 30.0.3 | `android-11.0.0_r48` | 30.0.3 | 30.0.5 |
| build-tools 31.0.0 | `android-12.0.0_r1` | 31.0.0 | 31.0.3 |
| build-tools 32.0.0 | `android-12.1.0_r1` | 32.0.0 | 32.0.0 |
| build-tools 33.0.3 | `android-13.0.0_r75` | 33.0.2 | 33.0.3 |
| build-tools 34.0.0 | `android-14.0.0_r1` | 34.0.0 | 34.0.5 |
| build-tools 35.0.1 | `android-15.0.0_r1` | 35.0.0 | 35.0.2 |
| build-tools 36.1.0 | `android-16.0.0_r4` | 36.1.0 | 36.0.1 |
| build-tools 37.0.0 | `android-17.0.0_r1` | 37.0.0 | 37.0.0 |
| platform-tools 29.0.6 | `platform-tools-29.0.6` | 29.0.6 | — |
| platform-tools 30.0.5 | `platform-tools-30.0.5` | 30.0.5 | — |
| platform-tools 31.0.3 | `platform-tools-31.0.3` | 31.0.3 | — |
| platform-tools 32.0.0 | `platform-tools-32.0.0` | 32.0.0 | — |
| platform-tools 33.0.3 | `platform-tools-33.0.3` | 33.0.3 | — |
| platform-tools 34.0.5 | `platform-tools-34.0.5` | 34.0.5 | — |
| platform-tools 35.0.2 | `platform-tools-35.0.2` | 35.0.2 | — |
| platform-tools 36.0.1 | `android-16.0.0_r4` | 36.0.1 | — |
| platform-tools 37.0.0 | `android-17.0.0_r1` | 37.0.0 | — |

截至 2026-12-14，`repository2-3.xml` 的 `channel-0` 最新正式版是 build-tools `37.0.0` 和 platform-tools `37.0.3`。Platform-tools 37.0.4 虽然没有 `preview` 元素，但属于 `channel-2`。37.0.3 尚未找到对应源码；`android-17.0.0_r2` 的模板为 37.0.1，不作替代。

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

`ci.yml` 在 PR 和 main push 上运行标准库单测及索引校验。`release.yml` 在 x86_64 Ubuntu 上构建并检查 ELF，在 ARM64 Ubuntu 的 bionic 容器中冒烟；全部通过后才发布，并从所有公开 Release 重建 `index.json`。它支持手动指定单个组件版本。`batch.yml` 每天 03:17 UTC 或手动运行，每次最多派发四个未发布版本；没有核实源码映射的版本会列出原因，失败版本等修复后手动重试。

已发布版本以索引为准。Build-tools 34.0.0、36.1.0、37.0.0，以及 platform-tools
34.0.5、35.0.2、36.0.1、37.0.0 均已发布并通过 ARM64 bionic 冒烟。旧标签缺少移植
所需文件时不使用其他版本冒充，也不写入索引。逐次 Actions 证据和跳过原因见
`RESULTS.md`。

## 版本发现、就近源码和无人值守回填

- `build-tools` 每天读取 Google `repository2-3.xml` 的 `channel-0` 正式 Linux 包，发现 `21.0.0` 起的全部版本；平台工具读取同一目录并补充 Google 官方修订历史中每个大版本的最后一个正式版。单次最多 6 个版本，构建并发上限为 5，按新到旧持续清空积压。
- 原生工具自动选择同一大版本内模板版本距离官方版本最近的 AOSP 标签；距离相同时取较新的标签。标签、模板、项目提交、原生工具列表和排除项写入 `aide-source.json`、Release source lock、索引 `source` 和 Release 说明。Java 工具仍从 Google Linux ZIP 取出并校验 SHA-1。
- build-tools 的 companion 是索引中同大版本已发布的 platform-tools；没有同时代条目时选择已发布的最新稳定版并在索引中如实记录。
- 失败默认至少间隔 24 小时重试，最多 3 次；随后写入 `failed.json` 并自动建立 `build-failure` issue。修复后可手动重跑单版本 `release.yml`，也可在 `batch.yml` 选择 `retry_failed` 立即重试积压错误；该选项保留每版原有尝试次数。成功发布会清除记录并关闭 issue。

### 原生工具清单

| build-tools 版本 | AOSP 构建的原生工具 |
|---|---|
| 21.x | `aapt`、`aidl`、`dexdump`、`zipalign`；没有 `aapt2`、`split-select` |
| 22.x–25.x | `aapt`、`aidl`、`dexdump`、`split-select`、`zipalign`；没有 `aapt2` |
| 26.x 及以后 | 上述工具加 `aapt2` |

冒烟会按包内清单测试：aapt/aapt2 资源编译和链接、aidl Java 生成、zipalign；有 D8 或 DX 时生成 DEX，26 起另外运行 dexdump。不存在的旧工具不会被伪造。

## 许可

仓库打包代码使用 MIT。包内各上游组件保留其许可证和 NOTICE。Google Android SDK 的专有部分不因本仓库的 MIT 许可而获得再分发授权。
