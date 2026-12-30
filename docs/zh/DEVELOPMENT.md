<sub>[English](../../DEVELOPMENT.md) · **中文**</sub>

# diting —— 贡献与开发指南

> [`README.md`](../../README.md)（[中文](README.md)）介绍 `diting` 的产品能力、安装与日常用法。
> 本文档聚焦本地开发环境、测试门禁、核心实现机制与跨仓协议同步。

`diting` 采用 **OpenSpec 2.x 规范驱动开发（SDD）**。任何改变可观察行为的改动都必须从最新 `main` 切出新分支，在 `openspec/changes/<id>/` 下建立变更提案（含覆盖六端面的 `## Surfaces` 章节），补齐自动化测试与同类回归防线，跑通 `make check`，并在**同一个 PR 合入前**归档进 `openspec/specs/<capability>/spec.md`。

## 核心工程文档入口

| 文档 | 作用 |
|---|---|
| [`AGENTS.md`](../../AGENTS.md) | 仓库唯一权威工程准则：目录结构、部署边界与 Review 阻断级硬规则 |
| [`docs/zh/architecture.md`](architecture.md)（[English](../architecture.md)） | 双仓库、六端面（`CLI` / `TUI` / `Daemon` / `Menu Bar` / `Relay` / `Mobile`）产品架构蓝图 |
| [`docs/zh/workflow.md`](workflow.md)（[English](../workflow.md)） | 分支命名、OpenSpec 2.x 生命周期、缺陷防控与举一反三（Bug-to-Guard）纪律、同 PR 归档 |
| [`docs/zh/TESTING.md`](TESTING.md)（[English](../../tests/TESTING.md)） | 权威测试方案 —— 新增或调整自动化测试前，必须先同步更新中英文测试矩阵 |
| [`docs/zh/RELEASE.md`](RELEASE.md)（[English](../RELEASE.md)） | 双架构打包、Developer ID 签名与 Apple 公证、Homebrew Tap 自动更新与发版测试报告规范 |
| [`openspec/README.md`](../../openspec/README.md) | `openspec/specs/` 下全部 33 个权威能力规范（Capability Specs）索引 |
| [`SECURITY.md`](../../SECURITY.md) | 密钥与隐私文件边界、泄漏轮换顺序、盲中继契约与主动探测安全防护 |
| [`docs/TROUBLESHOOTING.md`](../TROUBLESHOOTING.md) | 高频工程踩坑记录（OpenSpec 2.2.0 锁定、`TERM=dumb`、TCC `cdhash`、快照 `--check`） |

## 本地环境搭建与 Push 前全量门禁

```bash
git config core.hooksPath .githooks   # 启用本地 pre-push 钩子（拦截直推 main 与企业邮箱泄露）
uv sync --all-groups                  # 安装运行依赖 + 测试依赖 + PyInstaller 打包依赖
make helper                           # 编译并签名 helper/diting.app（钥匙串有 Developer ID 则自动采用，否则回退 ad-hoc）
open helper/diting.app                # 首次运行一次性授予「定位服务 → 蓝牙 → 通知」权限
uv run diting                         # 启动 TUI（自动优先调用仓库内 helper/diting.app）
```

提交或更新 PR 前，必须在本地跑通完整门禁（`make check`）：

```bash
make check
```

`make check` 串联执行全部 CI 必过检查：

```bash
uv run ruff check src tests scripts
uv run pytest
DITING_LANG=zh uv run pytest
(cd relay && npm test)
(cd helper && swift test)
uv run python scripts/tui_snapshot.py --mode regression --check
./scripts/check-design.sh
```

> **注意：** 校验 OpenSpec 请始终使用 `python3 scripts/openspec_check.py --specs`（已集成在 `./scripts/check-design.sh` 内，锁定 `@fission-ai/openspec@2.2.0`），不要裸跑未锁版本的 `openspec validate`；运行 TUI 快照回归必须带 `--check` 参数，否则断言失败不会返回非零退出码。

常用单项命令（`make help` 可查看全部目标）：

```bash
make test              # uv run pytest（单元测试 + Textual 烟雾测试）
make test-all          # 在 EN、DITING_LANG=zh、LC_ALL=zh_CN.UTF-8 三种语言环境下跑全量 pytest
make test-system       # TUI 合成快照回归（--mode regression --check）
make relay-test        # Cloudflare Worker + D1 + Durable Object 盲中继测试套件（54 条用例）
make helper-test       # 原生 macOS Swift XCTest 菜单栏与辅助包测试套件（L1 模型 + L2 AppKit 零截断/像素布局 + L3 集成）
make test-design       # 校验六层 × 六端面测试架构及 TESTING.md 100% 登记率
make design-check      # 工作流守卫 + OpenSpec 校验 + 归档卫生 + 中英文档对称 + 协议哈希清单 + 测试架构门禁
make sync-mobile       # 重新生成 companion-protocol 并同步共享字典至 ../diting-mobile，自动跑 Dart 一致性测试
make preview           # 重新渲染中英文 README 顶部的 TUI 预览 SVG
```

## 能力规范地图（33 个权威 Spec）

完整链接表见 [`openspec/README.md`](../../openspec/README.md)：

- **无线与局域网感知层：** `wifi-scanning`、`roam-detection`、`inventory`、`bluetooth-scanning`、`ble-decoders`、`mdns-scanning`、`lan-inventory`、`link-health`、`environment-monitor`
- **事件流、智能诊断与安全审计：** `events`、`event-log`、`salience`、`insights`、`threats`、`familiarity-store`、`scenes`、`analyze`、`anomaly-watchdog`
- **桌面端面与生命周期：** `tui-shell`、`wifi-detail-modal`、`ble-detail-modal`、`bonjour-detail-modal`、`cli`、`headless-capture`、`capture-sessions`、`macos-helper`、`permission-setup`、`installation`、`i18n`
- **手机端到端加密协同：** `companion-protocol`、`companion-bridge`、`companion-sync`、`remote-camera`

## 中英双语界面与文档对称纪律

英文与中文在 `diting` 中享有同等一等公民地位：

1. **界面与命令行人类文案（`src/diting/i18n.py`）。** `src/diting/` 内所有面向用户的字符串均经 `t(...)` 包装（英文原文作键），新增或修改任何键时必须在同一次提交中更新 `_ZH` 字典。TUI 列对齐必须使用 `pad_cells` / `fit_cells` 而非 `str.ljust`（中文字符占 2 个终端单元格）。
2. **文档镜像强制校验（`./scripts/check-design.sh` 第 4 步）。** 任何对 `README.md`、`DEVELOPMENT.md`、`CHANGELOG.md`（发版时）、`tests/TESTING.md`、`helper/README.md`（对应 `docs/zh/HELPER.md`）、`docs/<file>.md` 或 `docs/explainers/<file>.md` 的修改，必须在同一 PR 内同步更新 `docs/zh/` 下的中文镜像（仅 `docs/TROUBLESHOOTING.md` 与 `docs/design/` 豁免）。
3. **预览 SVG 同步。** `docs/preview*.svg` 与 `docs/preview*.zh.svg` 由 `docs/_capture_preview.py` 基于同一套合成后端生成；改动影响首屏渲染时请运行 `make preview`。

## 核心实现机制

### 从 BSSID 归并到物理 AP

`NetworkInventory` 通过两条受末字节邻近窗口约束的规则把多射频/多虚拟 SSID 聚簇到同一台物理 AP（`aps.yaml` 中的 `radio_overrides` 优先级始终最高）：

1. **前 5 字节一致 + 末字节 `+8` 窗口。** 企业级与 Mesh AP 通常按 `mgmt_mac + N`（`N` 一般为 `1..6`）分配射频 BSSID。要求末字节落在管理 MAC 之上 `+8` 以内并取最近匹配，可避免同一控制器从同段 OUI 分配多台相邻 AP（如 `…:3c:07`、`…:3c:15`、`…:3c:54`）时发生串台。
2. **第 2..5 字节一致 + 同一末字节窗口。** 部分厂商（如 H3C）将用户 SSID 与内部射频拆分在相邻 OUI 段（`40:fe:95:…` 与 `44:fe:95:…`），但中间第 2..5 字节的芯片序列号完全一致。按该窗口聚合可准确合并同一台物理 AP 的双段射频（随机碰撞概率约 `1 / 2^32`）。

### 通过 `SCDynamicStore` 读取稳定关联信道

`MacOSWiFiBackend` 从 `SCDynamicStore` 顶层 `CHANNEL` 字段读取当前关联信道，而非直接读 `CWInterface.wlanChannel().channelNumber()`。原因是 macOS 在保持关联期间会周期性切去其他信道做后台扫描，1 Hz 轮询 CoreWLAN 极易撞上跳频扫描瞬间导致信道假性抖动；`SCDynamicStore` 反映内核确认的稳态关联信道。

### 统一 `diting.app` 包与 LaunchServices TCC 归属机制

`helper/` 编译产出单一 universal2 原生应用包（`diting.app`，Bundle ID `dev.ccy.diting.desktop`，可执行文件 `diting-app`）：

- 无子命令启动时（`open helper/diting.app` 或 `/Applications/diting.app`），作为单实例 `.accessory` 菜单栏控制中心常驻，通过文件系统事件监听 `~/.diting/daemon-status.json`（空闲 CPU 接近 0%）；
- 带子命令调用时（`scan`、`connection`、`associate`、`ble-scan`、`camsnap`、`camstream`、`notify`、`*-status`），作为无头短进程并发执行，不抢占菜单栏单实例锁。在 macOS 26+ 上，终端直接 `exec` 的子进程无法继承 `.app` 的定位权限，因此 `scan` / `connection` 采用外层包装进程通过 `/usr/bin/open` 触发 LaunchServices 归属执行，并在超时信号下整组回收临时句柄。

### 跨仓库 `companion-protocol` 同步

本仓库维护权威的 `companion-protocol` JSON Schema、黄金加密测试向量、`manifest.json` SHA-256 清单（`src/diting/companion/protocol/`）、BLE 解码向量（`fixtures/ble-decoder-fixtures.json`）与 OUI/SIG 字典（`src/diting/data/`）。修改任一共享资产后请执行：

```bash
make sync-mobile         # 重新生成哈希清单 + 同步到 ../diting-mobile + 执行 Flutter conformance_test.dart
make sync-mobile-check   # 只读校验 ../diting-mobile 是否存在协议或字典漂移
```
