<sub>[English](../architecture.md) · **中文**</sub>

# diting 全生态架构与六端面蓝图

> **英文版镜像**：[`docs/architecture.md`](../architecture.md)。任何一边的修改
> 都必须在同一个 PR 里同步另一边。

`diting` 是一个跨 **两个代码仓库**、覆盖 **六个协同端面** 的无线与局域网监听产品，
底层由单一桌面核心引擎（`src/diting/` + `helper/`）和单一版本化端到端加密协议
（`src/diting/companion/protocol/`）驱动。

## 1. 仓库与分发拓扑

| 仓库 | 可见性 | 职责范围 | 分发与部署方式 |
|---|---|---|---|
| `chenchaoyi/diting`（`wifiscope`） | PUBLIC（MIT） | Python 采集与分析引擎、CLI、TUI、`diting daemon`、原生 macOS 菜单栏与 TCC 权限应用（`diting.app`）、Cloudflare Worker + Durable Object + D1 盲中继（`relay/`）、权威 `companion-protocol` 与共享 BLE/OUI 字典 | Git tag `vX.Y.Z` → `.github/workflows/release.yml`（Apple Developer ID 签名 + 官方公证装订的 arm64 / x86_64 归档包 + universal2 `diting.app` + 自动推送 `chenchaoyi/homebrew-tap` Cask）；短安装入口 `https://ccy.pub/diting/install` 与 `https://ccy.dev/diting/install`；中继手动部署 `cd relay && npm run migrate:remote && npm run deploy`（`https://diting-relay.ccy.dev`） |
| `chenchaoyi/diting-mobile` | PRIVATE | 双环境 Flutter 手机伴侣（iOS / Android）、iOS Notification Service Extension（本地解密 `opaque` 推送）、vendored `protocol/` 与共享 `assets/` | 独立移动端发布节奏（`scripts/deliver_ios.py` / Ad Hoc OTA / App Store） |

跨仓协议与共享字典同步通过 `make sync-mobile`（`scripts/sync_protocol.py`）自动执行，
并由桌面端 `./scripts/check-design.sh` 与移动端 `test/protocol/conformance_test.dart` 双重校验。

## 2. 六大端面职责与防漂移边界

每个改变可观察行为的 OpenSpec 提案（`openspec/changes/<id>/proposal.md`）都**必须**
包含 `## Surfaces` 章节，逐一声明对以下六个端面的影响（或注明「不适用及原因」）。

| 端面 | 目标受众 | 核心职责 | 明确不做什么 |
|---|---|---|---|
| **CLI**（`diting <cmd> --json`） | AI Agent 与自动化脚本 | 自描述 `capabilities --json` 清单、19 个规范子命令、`stdout` 纯净 JSON 快照、规范 JSONL 事件流、无头 `checkup` / `troubleshoot` / `outages` / `history` / `devices` / `notify` / `report` / `daemon` / `companion` 控制、确定性退出码（`0` / `1` / `2`） | 不依赖 GUI 交互阻塞弹窗，绝不泄露未捕获 traceback |
| **TUI**（`diting`） | 终端前的工程师 | 高密度 4 面板实时仪器（物理 AP 聚簇、信道负载、BLE 原始协议解码、Bonjour TXT、LAN 主机交互探测、实时 σ 曲线、`w` 7 天网络健康周报弹窗） | 不承担开机常驻职责（检测到 `daemon.lock` 时自动静默自身 Companion 外发与断网写盘） |
| **Daemon**（`diting daemon`） | 7x24 无人值守哨兵 | 用户级 macOS `launchd` 服务（`~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`），持续监测局域网/链路/断网、汇总 7 天稳定性与陌生设备驻留、热加载 `~/.config/diting/notifications.json` 门控通知、执行 E2EE 手机同步与远端指令、原子写入 `~/.diting/daemon-status.json`（`0600`） | 无图形界面，不需要 `sudo` 或 root 权限 |
| **Menu Bar**（`diting.app`） | 日常 Mac 桌面用户 | 克制单色优先的原生 SwiftUI `.accessory` 浮窗（`dev.ccy.diting.desktop`，≤15 个 Swift 文件）：一句话实时网络结论、低噪指标条、内联通知与自启设置、点击 macOS 系统通知直达设备核查 / 历史 / 隐私体检抽屉、7 天健康摘要、零终端内联二维码配对与对端手机识别、TCC 权限引导，同时兼任无头传感器子命令（`scan`、`connection`、`ble-scan`、`camstream`、`notify` 等） | 不重画 TUI 130 列高密 Wi-Fi/BLE 大表，不堆砌花哨彩色胶囊，不做重型多窗口桌面客户端 |
| **Relay**（`relay/` @ `diting-relay.ccy.dev`） | 跨网零知识盲中继 | 密文存储转发（D1）、Durable Object WebSocket 实时唤醒（`ChannelHub`）、零 PII 设备级推送偏好与冷却过滤（`push_devices.prefs_json`）、带通道折叠 ID 的 `opaque` APNs 门铃推送、解绑通道 `403 channel revoked` 墓碑拦截 | 永不持有密钥、不解密业务明文、不建账号与 SaaS 付费墙 |
| **Mobile**（`diting-mobile`） | 便携双环境伴侣 | **本机工作区**（手机 BLE 信号寻物雷达 + `follows_you` 反尾随、同网自动融合 Mac ARP 的 LAN 扫描、Bonjour、连接页含蜂窝/断网/测速 Bufferbloat/Wi-Fi 死角打点）+ **远端工作区**（家中 Mac 实时概览、7 天周报卡、跨网持久家中 LAN 设备表、远程体检/WoL/端口探测/备注信任、按需远程摄像头）+ **统一通知中心**（`全部 / 本机 / 远端` 多维过滤收件箱） | 不做 ARP 欺骗断网攻击，不做黑盒营销安全分 |

## 3. 统一桌面运行时：`diting daemon` 与 `diting.app`

1. **单一签名应用包（`diting.app`）**：
   - 统一替代旧版独立 `diting-tianer.app`，同时在 `_helper.find_helper()` 中保留对旧路径的无感兼容回退；
   - 无子命令（或带 `--menubar`）启动时，`diting-app` 对 `~/.diting/menubar.lock` 加排他 `flock` 锁，以单实例菜单栏浮窗常驻，通过文件系统事件按需读取 `~/.diting/daemon-status.json`（空闲 CPU 接近 0%）；
   - 带传感器子命令（`scan`、`connection`、`associate`、`ble-scan`、`camsnap`、`camstream`、`notify`、`*-status`）启动时，绕过菜单栏单实例锁直接无头并发执行；
   - 正式发版使用 Apple Developer ID Application 团队证书（`Team 2337SY8FRT`）配合 Hardened Runtime 签名并通过 Apple 官方公证与票据装订，使定位、蓝牙、摄像头、通知四项 TCC 授权稳定绑定在团队标识上，跨版本升级无需重复授权。
2. **Daemon 与 TUI 共存防冲突**：
   - `diting daemon` 在 `~/.diting/daemon.lock` 中同时校验 PID 与进程启动时间 `lstart`，杜绝宿主机 PID 复用导致的假阳性判断；
   - 守护进程运行期间打开终端 TUI，顶栏自动标注 `守护进程：运行中`，并将 Companion `.seq` 递增、远端指令轮询与 `~/.diting/diting-outages.jsonl` 落盘权完全交由 `daemon` 统一维护。

## 4. 移动端双环境与统一通知中心

- **全局顶栏环境切换器（`本机 | 远端`）**：在手机当前所在网络与远端配对 Mac 家庭网络之间一键切换整套工作区。
- **自适应 4 + 4 底部导航栏（零灰置失效 Tab）**：
  - **本机模式**：`蓝牙` · `设备` · `服务` · `连接`（集成蜂窝/网卡信息、断网统计、测速与 Bufferbloat、房间信号打点）。
  - **远端模式**：`概览`（实时链路 + 7 天健康与新设备周报卡）· `设备`（异网持久可见家中完整 ARP 清单）· `相机` · `安全`（远端房间与路由器安全审计）。
- **跨环境统一通知中心（`EventsDrawer`）**：不随主界面模式切换而割裂，单条时间轴混排 `[本机]` 与 `[远端]` 事件，支持来源、仅告警、分类、时间窗与全文检索组合过滤；后台收到的 `opaque` APNs 门铃由 iOS Notification Service Extension 在本地即时解密展示。

## 5. 跨端端到端加密协议（`companion-protocol` v4）

由 `src/diting/companion/protocol/` 权威定义，全程使用 libsodium XSalsa20-Poly1305（`secretbox`）端到端密封：

- **桌面 → 手机密封事件**：按显著度门控的无线/局域网/链路异常、`lan_snapshot`（含主机 `alias` 与 `trust_state`）、`desktop_status`（链路、场景、设备计数、相机授权态、`notification_prefs` 及 7 天健康摘要）、`checkup_result`（摄像头、追踪器与带结构化人话处置建议 `findings_detail` 的网关 UPnP/NAT-PMP/DNS 审计结论）、`command_ack` 以及 `camera_frame` / `camera_session`。
- **手机 → 桌面密封控制指令**：`companion.hello`、`lan.refresh`、`lan.wol`（严格校验单播 MAC）、`device.alias`（备注 + 信任态）、`checkup.run`、`lan.port_scan`（严格限制在桌面当前活跃私有子网内防 SSRF）、`notifications.configure`（将手机端通知模式、免打扰、冷却间隔与分类偏好同步至 Mac 上游门控），以及 `camera.snapshot` / `camera.start` / `camera.stop` / `camera.heartbeat` / `camera.quality`。

## 6. 已交付架构演进阶段

- **Stage 0 — 架构蓝图与 SDD 工程防线**：六端面 `## Surfaces` 门禁、Bug-to-Guard 举一反三同类排查纪律、结构化发版测试报告门禁、`make sync-mobile` 自动化同步。
- **Stage 1 — `diting-mobile` 双环境与统一通知中心**：`本机 | 远端` 全局切换器、4+4 自适应底栏、异网持久家中设备清单、多维过滤 `EventsDrawer`。
- **Stage 2 — 协议 v4、路由器网关审计与桌面 LAN 交互化**：`desktop_status` / `checkup_result` / `command_ack` 与 5 类远端指令、UPnP/NAT-PMP/DNS 网关审计、桌面 `LANDetailScreen` 交互探测与 `diting outages`。
- **Stage 3 — `diting daemon`、`diting.app` 菜单栏与移动能力深化**：用户级 `launchd` 守护、五分区 SwiftUI 菜单栏内联扫码配对、移动端 `follows_you` 反尾随与测速/Bufferbloat/Wi-Fi 死角实测。
- **v3.1 — 官方公证分发体系与 7x24 网络健康周报**：CI 自动 Developer ID 签名与 Apple 公证装订、`chenchaoyi/homebrew-tap` 自动推版、`ccy.pub` / `ccy.dev` 双短链分发，以及贯穿 CLI / TUI / Daemon / Menu Bar / Mobile 的 7 天网络稳定性、故障归因与新设备驻留周报。
