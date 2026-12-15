# AIDE-Plus-SDK 补发结果（2026-12-14）

本轮先 `git pull --ff-only`，按 `sources.json` 和 Google `repository2-3.xml` 的正式
版本执行。所有已发布资产均由 Actions 的 `build → smoke → publish` 流程生成；
`index.json` 只包含已完成并可下载的 Release，不为失败或跳过的版本添加条目。

## 已发布

| 版本 | Release / Actions | 资产（bytes） | SHA-256 | 冒烟 |
|---|---|---:|---|---|
| build-tools 34.0.0 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-34.0.0) · [49318082021](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49318082021) | 38,134,536 | `326f3b9b3680d945001581a0108791e3149798c06291bc678f5f553fe3ea39ef` | `aapt2 compile/link`、`zipalign -c`、`aidl` 生成 Java、D8 和 `dexdump` 通过 |
| build-tools 36.1.0 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-36.1.0) · [49319841647](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49319841647) | 16,189,240 | `82d128c6723a011417a37acbb3caa3b67640041b98226528f79e20b3efcef7c0` | 同上，ARM64 bionic smoke 通过 |
| build-tools 37.0.0 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-37.0.0) · [49319849681](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49319849681) | 18,391,052 | `cd496738ff3d170bc8ba61e1a8fa3a3773d6ecbfe8c16fbc1fc39507a39ca671` | 同上，Android 17 新资源/ART 源码布局分支通过 |
| platform-tools 34.0.5 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-34.0.5) · [49318087867](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49318087867) | 18,003,048 | `432470e8e89f7899747ca9d37208a3aa41cd56304965956b08a0247818824c42` | `adb`/`fastboot` 版本、SQLite 建表/读回 `42` 通过 |
| platform-tools 35.0.2 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-35.0.2) · [49301557367](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49301557367) | 18,238,120 | `a631845849e0956889db7dc69e988e1f3f9bec5f9b211a86f86d8a59973f1eac` | 同上 |
| platform-tools 36.0.1 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-36.0.1) · [49327415931](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49327415931) | 3,020,032 | `4ba63dedc565649b2b038731d22dd593103bd771332562d5560dd24f847339b0` | `adb`/`fastboot` 版本、SQLite 建表/读回 `42` 通过 |
| platform-tools 37.0.0 | [Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/platform-tools-37.0.0) · [49333936514](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49333936514) | 3,169,324 | `d82a0e8bbbd199e3b2f3803361fbd943a7f29f3bef6b5324c32e5905aa4b6286` | `adb`/`fastboot` 版本、SQLite 建表/读回 `42` 通过；Android 17 新 fastboot/libcutils/netlink 源布局接入 |

36.1.0 和 37.0.0 的配套 platform-tools 分别是 36.0.1、37.0.0。36.0.1 的
[49327415931](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49327415931)
已完成 build、ARM64 bionic smoke 和发布，索引已更新。37.0.0 的
[49327424778](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49327424778)
在链接 fastboot 时发现 Android 17 新增的 `h2h_workaround.cpp` 与
`sockets_utils.cpp` 尚未接入；已补入 AOSP 原文件，
[49331204503](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49331204503)
修正后由
[49333936514](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49333936514)
完成 build、ARM64 bionic smoke 和发布，索引已更新。两次较早运行还曾缺少 e2fsprogs 新增
`orphan.c`/`getenv.c`/`create_inode_libarchive.c`，已修正。

## 失败或跳过

| 版本 | Actions / 证据 | 原因与处理 |
|---|---|---|
| build-tools 29.0.3 | — | `android-10.0.0_r47` 的模板是 29.0.2，不能冒充 29.0.3，按 `sources.json` 跳过 |
| build-tools 30.0.3 | [49320051550](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320051550) | `android-11.0.0_r48` 远端标签不存在，源码获取重试后仍为 `fatal: couldn't find remote ref` |
| build-tools 31.0.0 | [49320042062](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320042062) | Android 12 旧源树缺少当前移植所需的 pcre/zopfli/lz4 CMake 目录，且 Abseil 找不到 gtest target |
| build-tools 32.0.0 | [49320026290](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320026290) | 同上，旧源树 CMake 目录不匹配；未用别的版本冒充 |
| build-tools 33.0.3 | — | `android-13.0.0_r75` 模板实际为 33.0.2，按源码版本规则跳过 |
| build-tools 35.0.1 | — | `android-15.0.0_r1` 模板实际为 35.0.0；没有核实到 35.0.1 对应 AOSP 模板，跳过 |
| platform-tools 29.0.6 | [49319075752](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49319075752) | 官方对应 AOSP 标签/项目组合与当前端口不匹配，旧版依赖清单无法配置 |
| platform-tools 30.0.5 | [49319068050](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49319068050) | `platform-tools-30.0.5` 标签不存在，源码获取失败 |
| platform-tools 31.0.3 | [49320075366](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320075366) | 官方源树缺少端口所列旧版文件，且下载遇到 Google 429；未发布 |
| platform-tools 32.0.0 | [49320067775](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320067775) | `libbase/posix_strerror_r.cpp`、selinux/e2fsprogs、fs_mgr 路径不在该标签 |
| platform-tools 33.0.3 | [49320059443](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49320059443) | selinux/e2fsprogs/fs_mgr 旧布局与端口不匹配 |
| platform-tools 36.0.1（第一次） | [49321278237](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49321278237) | 新 e2fsprogs 符号未接入：`ext2fs_default_orphan_file_blocks`、`ext2fs_create_orphan_file`、`ext2fs_safe_getenv`、`__populate_fs_from_tar`；已加入并重跑 |
| platform-tools 37.0.0（第一次） | [49321750515](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49321750515) | 同一组 e2fsprogs 新符号；已加入并重跑 |
| platform-tools 37.0.0（重试） | [49327424778](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49327424778) | Android 17 fastboot 链接缺少 `is_h2h_device` 与 `toggle_O_NONBLOCK`；对应的 AOSP `h2h_workaround.cpp`、`sockets_utils.cpp` 已接入 |
| platform-tools 37.0.0（再次重试） | [49331204503](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49331204503) | adb 链接还缺少 Android 17 的 `NetlinkMessage` 实现；接入 AOSP `usb_linux_netlink.cpp` 后由 49333936514 成功发布 |
| platform-tools 37.0.3（最新正式） | — | `repository2-3.xml` channel-0 有正式包，但截至本轮没有可核实的 AOSP 源码模板；`android-17.0.0_r2` 只有 37.0.1，不能替代。37.0.4 是 channel-2 预览，不采用 |

注：49327805553/49327819915 是一次短暂的 Android 13 port 试验；该 port 没有当前
打包器要求的 `repos.json`，因此立即失败。已回退到兼容的 port-35 选择；其最终旧版
失败仍以表中的 493200* 源码布局日志为准。

## AIDE+ 接入

继续使用 <https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-SDK/main/index.json>。
build-tools 安装到 `android-sdk/build-tools/<version>`，platform-tools 安装到
`android-sdk/platform-tools`；build-tools 的 `companions` 是真实 package ID，而不是
伪版本。AIDE+ 需要读取 `companions`，分别下载/校验两个资产，并保留原有
cmdline-tools 来源（本仓库不再分发 cmdline-tools）。本轮新增的是 Android 17 的
`FlagNotEnabledResourceRemover`、`calloc_arena_pool`、分离 `system/fs/fs_mgr`、
Android 16/17 的 Brotli include，以及按 Protobuf 版本选择 FastDeploy 的 javalite JAR；
安装路径和 API 28 动态 PIE 约束没有变化。

与 Homu 的差异仍是：本仓库拆分 kind；只保留六个 Build Tools 原生核心工具和八个
Platform Tools 工具；官方包中的 RenderScript、host linker/LLVM/BCC 文件不会冒充
Android bionic 工具；cmdline-tools、licenses 由 AIDE+ 原有来源处理。


## 2026-12-15 自动回填记录

- 提交 `77d60a0` 启动自动发现、就近 AOSP 模板选择、失败记录和 issue 机制；`720928e`、`c08caa4`、`55ca272` 继续修复旧版移植。
- 实际批次：[49441853977](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49441853977)；修复后单独重跑：[49446502912](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/actions/runs/49446502912)。
- 已发布并进入索引：build-tools `21.0.0`（[Release](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/releases/tag/build-tools-21.0.0)，资源/zipalign/aidl/ARM64 ELF 通过；旧 DX 的 dexdump 结构检查记录为兼容性跳过）、platform-tools `36.0.2`、`37.0.3`。
- 当前失败记录由 workflow 写入 `failed.json`：35.0.0、35.0.1（Android 15 `cgroup` API 兼容性）、36.0.0（ART aconfig 生成头）、21.0.0 的首次尝试（随后已成功）、37.0.3 的首次尝试（`mdnsresponder` 没有 r2 标签，随后改为 r1 并成功）。35.0.1 达到三次后自动打开 [issue #1](https://github.com/AndroidIDE-CN/AIDE-Plus-SDK/issues/1)。
- 旧版本本地交叉构建证据：Android 5.0–7.1 的 21–25 代表包共 24 个 ELF 通过 API 28 sysroot 检查；21 和 22–25 的原生清单见 README。
