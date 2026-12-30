<sub>[English](../architecture.md) · **中文**</sub>

# diting 全生态架构与六端面蓝图

> **英文版镜像**：[`docs/architecture.md`](../architecture.md)。任何一边的修改
> 都必须在同一个 PR 里同步另一边。

`diting` 是一个跨 **两个仓库**、覆盖 **六个端面** 的网络与无线信号监听产品，
底层由单一核心引擎（`src/diting/`）和单一版本化端到端加密协议
（`src/diting/companion/protocol/`）驱动。

## 1. 仓库拓扑

| 仓库 | 可见性 | 职责范围 | 发布方式 |
|---|---|---|---|
| `chenchaoyi/diting`（`wifiscope`） | PUBLIC（MIT） | Python 核心引擎、CLI、TUI、`diting daemon`、原生 macOS 菜单栏应用（`diting.app`，逐步替代 `diting-tianer.app`）、Cloudflare Relay（`relay/`）、权威 `companion-protocol` 与共享 BLE/OUI 字典 | Git tag `vX.Y.Z` → `.github/workflows/release.yml`（arm64/x86_64 tarball + universal2 bundle）；手动 `cd relay && npm run migrate:remote && npm run deploy` |
| `chenchaoyi/diting-mobile` | PRIVATE | 双环境 Flutter 伴侣应用（iOS/Android）、vendored `protocol/` 与共享 `assets/` | 独立移动端发布节奏（`scripts/deliver_ios.py` / App Store） |

跨仓同步由 `make sync-mobile`（`scripts/sync_protocol.py`）自动化完成，并在
`diting-mobile` 中通过 `test/protocol/conformance_test.dart` 强校验。

## 2. 六大端面职责与防漂移边界

每个新建的活跃 OpenSpec 提案（`openspec/changes/<id>/proposal.md`）都**必须**
包含 `## Surfaces` 章节，明确说明本次变更对六个端面的影响（或写明「不适用及原因」）。

| 端面 | 目标受众 | 核心职责 | 明确不做什么 |
|---|---|---|---|
| **CLI**（`diting <cmd> --json`） | AI Agent 与脚本 | 结构化快照、JSONL 流、退出码契约、无头 `checkup` / `analyze` / `troubleshoot` / `daemon` 控制 | 不依赖 GUI、不弹交互阻塞窗 |
| **TUI**（`diting`） | 工程师实时深挖 | 高密度 4 面板仪表盘（BSSID 聚簇、信道拥挤、BLE 原始解码、Bonjour TXT、σ 折线、键盘钻取） | 不负责开机常驻守护（检测到 `daemon` 运行时自动静默自身 Companion 上报防重复推送） |
| **Daemon**（`diting daemon`） | 24×7 无人值守家庭哨兵 | 用户级 macOS `launchd` 服务（`~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`），持续采集、E2EE 协同推送与指令响应、滚动日志、原子写 `~/.diting/daemon-status.json`（`0600`） | 无界面、不需要 root 权限 |
| **Menu Bar**（`diting.app`） | 日常 Mac 轻控制面板 | 原生 Swift `.accessory` 菜单栏 Popover（严格 ≤15 个 Swift 文件）：链路/守护一瞥、启停 `daemon` 与开机自启、配对 QR、远程相机隐私开关、TCC 权限引导、一键巡检/打开终端 TUI、系统通知点击落点；同时承接无头子命令（`scan`/`ble-scan`/`camstream` 等） | 不重画 TUI 130 行 Wi-Fi/BLE 实时大表，不做重型多标签桌面窗口 |
| **Relay**（`relay/`） | 跨网盲中继 | 密文存储转发、WS 实时唤醒、APNs 门铃推送、撤销通道墓碑拦截 | 永不解密、不存业务明文、不建账号付费墙 |
| **Mobile**（`diting-mobile`） | 便携双环境伴侣 | **本机模式**（手机硬件：BLE 寻物/反尾随、LAN 同网融合 Mac ARP、Bonjour、连接含原 Radio/Outage/测速）+ **远端模式**（家中 Mac 概览、远端完整 ARP 设备、远程相机、远端巡检/WoL）+ **统一通知中心**（跨环境混排 + 多维过滤） | 不做 ARP 欺骗断网、不做黑盒营销安全分 |

## 3. 桌面端演进：`diting daemon` 与 `diting.app`

1. **退场 `diting-tianer`，统一为 `diting.app`**：现有 `helper/` Swift bundle
   已经自带 `LSUIElement=true`、`AppIcon.icns` 与 4 项 TCC 权限声明。将菜单栏
   UI 直接融合进同一个 bundle，命名为 **`diting.app`**（对外展示名 `diting`，
   可执行文件 `diting-app`，Bundle ID 迁移至 `dev.ccy.diting.desktop`）。
   - 带已知子命令（`scan`、`ble-scan`、`camstream`、`notify` 等）仍作为无头短进程
     并发运行，不走单实例限制；
   - 无参数 / `--menubar` 启动为单实例菜单栏常驻应用，通过文件系统监听读取
     `~/.diting/daemon-status.json`（常态接近 0% CPU），仅在用户点击动作时调用
     `diting <cmd> --json`；
   - 支持可选 Developer ID 签名使 TCC 权限跨版本升级不丢失（开源本地编译自动回退
     ad-hoc）；`_helper.find_helper()` 优先找 `diting.app` 并兼容回退旧
     `diting-tianer.app`；`install.sh` 与 `diting update` 升级前优雅退出菜单栏、
     清理旧包、原子安装新版并按需重拉起菜单栏。
2. **Daemon 与 TUI 共存防重**：`diting daemon` 持有 `~/.diting/daemon.lock`。终端
   打开 `diting` TUI 时若检测到 `daemon` 在跑，自动静默 TUI 的 Companion 外发与
   指令轮询（避免双发推送与 `.seq` 竞争），副标题栏展示 `daemon: active`。

## 4. 移动端双环境与统一通知中心

- **全局顶栏环境切换器（`本机 | 远端`）**：清晰切换当前手机所在网络与远端配对 Mac 网络。
- **自适应 4 + 4 底部 Tab 栏（零灰置项）**：
  - **本机模式**：`蓝牙` · `设备` · `服务` · `连接`（将原 `Radio` 蜂窝/接口信息整合进连接页顶部卡）。
  - **远端模式**：`概览` · `设备` · `相机` · `安全`。
- **异网持久可见家中设备**：`diting-mobile` 持久化配对 Mac 的 `lan_snapshot`，在
  公司或 5G 下可在 `远端 → 设备` 直接查看家里全部设备；同网时依然自动融合到 `本机 → 设备`。
- **统一通知中心（`EventsDrawer`）**：不随主界面环境切换而割裂，默认 `全部` 按时间
  倒序混排双环境事件（每行带 `[本机]` / `[远端]` 来源标签），内部支持来源三态
  （`全部 / 本机 / 远端`）、`仅告警`、分类 Chips、时间范围与全文搜索组合过滤，
  点击事件详情可直接触发跨环境操作。

## 5. 跨端协议 `companion-protocol` v4 演进

在 `src/diting/companion/protocol/` 统一演进并通过 `make sync-mobile` 同步：

- **新增静默状态事件（Desktop → Mobile）**：`desktop_status`（心跳 + 链路/场景/计数/相机）、
  `checkup_result`、`command_ack`，以及 `lan_snapshot` 主机可选字段 `alias` / `trust_state`。
- **新增密封远端指令（Mobile → Desktop）**：`lan.refresh`、`lan.wol`（严格校验单播 MAC）、
  `device.alias`、`checkup.run`、`lan.port_scan`（严格限定桌面当前私有子网防 SSRF）。

## 6. 分阶段交付路线

1. **Stage 0 — 架构文档与双仓工作流升级**：双仓落库架构文档、更新 OpenSpec/发版/测试工作流、
   `## Surfaces` CI 门禁、缺陷防控与举一反三规范、结构化发版测试报告门禁、`make sync-mobile`。
2. **Stage 1 — `diting-mobile` 双环境 + 统一通知中心**：全局切换器、4+4 自适应 Tab 栏、
   异网持久远端设备表、多维过滤统一通知中心。
3. **Stage 2 — 协议 v4 + 桌面端交互对齐**：`desktop_status` / `checkup_result` / `command_ack`
   与 5 个远端控制指令、桌面 `LANDetailScreen` 交互化与 `Outage Log`。
4. **Stage 3 — `diting daemon` + `diting.app` Menu Bar + 移动能力深化**：`launchd` 常驻守护、
   统一 `diting.app` 菜单栏（退场 `diting-tianer`）、Developer ID 签名支持、移动端反尾随与
   Speed Test / Bufferbloat / Wi-Fi 死角实测。
