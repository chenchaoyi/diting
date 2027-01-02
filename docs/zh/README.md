<p align="right">
  <a href="../../README.md">English</a> · <strong>中文</strong>
</p>

<p align="center">
  <img src="../logo.svg" alt="diting" width="320">
</p>

<p align="center">
  <strong>你的 Mac 听见了什么，告诉你。</strong>
  <br>
  <sub>macOS 上的无线与网络监听台 —— Wi-Fi、BLE、Bonjour、局域网设备、链路健康、RF 扰动、房间隐私巡检与手机端到端加密协同。</sub>
</p>

<p align="center">
  <a href="https://github.com/chenchaoyi/diting/actions/workflows/test.yml"><img src="https://github.com/chenchaoyi/diting/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/chenchaoyi/diting/releases"><img src="https://img.shields.io/github/v/release/chenchaoyi/diting?display_name=tag&cacheSeconds=300" alt="release"></a>
  <a href="../../LICENSE"><img src="https://img.shields.io/github/license/chenchaoyi/diting?cacheSeconds=300" alt="license"></a>
</p>

---

<p align="center">
  <img src="../preview.zh.svg" alt="diting TUI – Wi-Fi 视图" width="100%">
  <br>
  <sub><i>Wi-Fi 视图（默认）—— 可见 BSSID 按物理 AP 聚簇，实时网关 + 外网探针、信道诊断与漫游记录同屏呈现。</i></sub>
</p>

<p align="center">
  <img src="../preview-ble.zh.svg" alt="diting TUI – BLE 视图" width="100%">
  <br>
  <sub><i>BLE 视图（按 <code>n</code> 在 Wi-Fi / BLE / Bonjour / LAN 四视图间循环）—— 上方「已连接」外设，下方「正在广播」设备，按公开广播协议精准解码标识。</i></sub>
</p>

<p align="center">
  <img src="../preview-events.zh.svg" alt="diting TUI – 事件浏览器" width="100%">
  <br>
  <sub><i>事件浏览器（按 <code>m</code> 打开）—— 最近 1000 条漫游 / 扰动 / 延迟 / 丢包 / 链路 / 设备事件，附各 AP σ 基线表与最近一小时 σ 走势 sparkline。</i></sub>
</p>

## 能力速览

`diting` 把一台 Mac 变成覆盖六个协同端面的无线与局域网监听仪器：

| 端面 | 入口 | 核心职责 |
|---|---|---|
| **TUI 终端仪表盘** | `diting` | 高密度四面板终端界面：物理 AP 聚簇、BLE 协议解码、Bonjour TXT 透视、LAN 主机交互操作、实时 σ 曲线与 7 天网络健康周报弹窗（`w`）。 |
| **菜单栏控制中心** | `diting.app` | 克制单色优先的原生 SwiftUI `.accessory` 浮窗：一句话实时网络诊断结论、低噪指标条、内联通知控制（`仅重要` / `仅安全` / `全部` / `关闭` + 临时免打扰）、7 天稳定性摘要、零终端扫码配对手机、内联设备核查 / 历史 / 隐私体检抽屉，以及一键拉起 TUI。 |
| **7x24 后台哨兵** | `diting daemon` | 用户级 `launchd` 常驻服务（`dev.ccy.diting.daemon`）：关闭终端后持续记录局域网设备进出、Wi-Fi / 网关 / 外网断网账本、7 天故障归因与陌生设备驻留，并响应手机端加密远程指令。 |
| **Agent 与脚本 CLI** | `diting <cmd> --json` | 自描述（`diting capabilities --json`）、JSON 优先的命令行接口：规范 JSONL 事件流、稳定英文键、零 traceback 泄露与确定性退出码（`0` / `1` / `2`）。 |
| **零知识盲中继** | `relay/`（`diting-relay.ccy.dev`） | Cloudflare Worker + Durable Object WebSocket + D1 盲中继：只存储转发 libsodium `secretbox` 密文，默认发送无明文内容的 `opaque` APNs 门铃通知。 |
| **双环境手机伴侣** | `diting-mobile` | iOS / Android 双环境应用：**本机模式**（手机当前网络的 BLE 信号寻物雷达、反尾随检测、LAN 同网融合扫描、Bonjour、测速与 Bufferbloat / Wi-Fi 死角实测）+ **远端模式**（异地查看家中 Mac 链路概览、7 天周报卡、持久家中设备清单、远程体检 / WoL / 端口探测、按需远程摄像头）+ 跨环境统一通知中心。 |

## 快速开始

### 一行命令安装（推荐）

国内网络可直接使用国内边缘加速入口（无需访问 `raw.githubusercontent.com`）：

```bash
curl -fsSL https://ccy.pub/diting/install | bash
diting
```

海外网络可使用全球主站入口：

```bash
curl -fsSL https://ccy.dev/diting/install | bash
```

### 通过 Homebrew Tap 安装

```bash
brew install --cask chenchaoyi/tap/diting
diting setup
diting
```

`chenchaoyi/tap/diting` 会同步安装 `diting` 命令行工具与 `/Applications/diting.app` 菜单栏应用。

### 官方公证签名与 macOS 权限继承

- **零开发环境依赖。** 发布包自带独立可执行二进制与 universal2 原生 `diting.app` 包（`curl` 安装落于 `~/.local/share/diting/` 与 `~/Library/Application Support/diting/`；Homebrew Cask 落于 `/Applications/diting.app`），机器上不需要装 Python、`uv` 或 Xcode 命令行工具。
- **Apple Developer ID 签名与官方公证（Notarized）。** 正式版 `diting` 与 `diting.app` 均以固定 Apple Developer ID 团队证书配合 Hardened Runtime 签名，并通过 Apple 公证与票据装订（Stapled）。Gatekeeper 直接放行，且 macOS **定位服务、蓝牙、通知、摄像头** TCC 授权锚定在开发者团队标识上——后续升级版本**永久保留既有授权，不会每次更新反复弹窗**。
- **首次运行渐进授权。** 首次启动（或随时执行 `diting setup`）时，`diting.app` 会按顺序逐项引导授予「定位服务 → 蓝牙 → 通知」权限。

> **为什么必须带 `.app` 包？** macOS 14.4+ 会将未获「定位服务」授权进程的 Wi-Fi SSID 与 BSSID 遮蔽为 `None`，CoreBluetooth 也强制要求 `.app` 声明蓝牙用途。纯终端二进制无法进入系统隐私授权列表；由 `diting.app` 一次性持有授权后，CLI、TUI、后台守护与菜单栏即可共享真实传感器数据。

### 版本升级与镜像控制

```bash
diting update --check     # 检查是否有新版本
diting update             # 原地升级（Homebrew 安装会自动委托执行 `brew upgrade --cask diting`）
```

锁定指定版本或显式指定 GitHub Release 资产镜像策略：

```bash
DITING_VERSION=v3.4.0 curl -fsSL https://ccy.pub/diting/install | bash
DITING_INSTALL_MIRROR=ghproxy curl -fsSL https://ccy.pub/diting/install | bash
```

当 GitHub Release 直连下载超时（`curl --max-time 20`）时，安装脚本会自动轮询公开镜像链（`ghfast.top` → `gh-proxy.com` → `ghproxy.net`），自动识别并跳过伪装成 HTTP `200` 的 HTML 报错页，并强制用 `SHASUMS256.txt` 校验归档哈希，杜绝恶意镜像篡改安装包。`DITING_INSTALL_MIRROR` 其它可选值：

- `github` —— 仅走 GitHub 官方源，禁用一切镜像回退。
- `https://你的代理域名/` —— 使用自建前缀代理（格式 `<代理><github-url>`）。

如果在特殊受限网络下连 `ccy.pub` 与 `raw.githubusercontent.com` 都无法直连（`SSL_ERROR_SYSCALL`），可通过代理前缀先将安装脚本下载到本地审阅后再运行（直接把第三方代理返回的脚本管道进 `bash` 意味着信任该代理的脚本正文，`SHASUMS256.txt` 仅保护后续下载的二进制归档）：

```bash
curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/chenchaoyi/diting/main/install.sh -o install.sh
less install.sh
bash install.sh
```

### 从源码运行（贡献者路径）

需要 macOS 13+、Python 3.11+、[uv](https://docs.astral.sh/uv/) 与 Xcode 命令行工具（用于编译 Swift `helper/diting.app`）：

```bash
git clone https://github.com/chenchaoyi/diting.git
cd diting
uv sync --all-groups
make helper               # 编译并签名 helper/diting.app
open helper/diting.app    # 一次性授予「定位服务 → 蓝牙 → 通知」权限
uv run diting
```

`uv run diting` 与线上安装的 `diting` 可在同一台 Mac 上互不干扰地共存：开发路径始终优先使用仓库内的 `helper/diting.app`。

## 为什么需要它

macOS 时刻感知着周围密集的无线与网络信号——Wi-Fi 广播进出、蓝牙信标在房间低语、局域网设备响应 ARP 与 Bonjour、网关延迟拉长、底噪起伏——但系统自带界面几乎什么都不告诉你。状态栏 Wi-Fi 只显示*当前*连着的那格信号；蓝牙设置只列配对过的配件，从不展示房间里正在广播什么；当信号满格却因上游丢包而视频卡顿时，系统没有任何入口帮你定位根因。

`diting` 直接调用 CoreWLAN、CoreBluetooth、SCDynamicStore 与本地探针，把被隐藏的现场摊开在桌面上：

- **Wi-Fi 可见性。** 范围内每个 BSSID 按**物理 AP 聚簇**，在原始扫描数据之上给出可读诊断：可见 BSSID 数、AP 信道负载（`BSS Load` IE）、802.11r/k/v 快速漫游能力位、同频拥挤度、最空闲信道建议与 0–100 漫游评分。每次漫游实时落盘，明确区分 `[同 AP 切频段]` 与 `[跨 AP 漫游]`。
- **BLE 深度识别。** 上下分区呈现：上方是当前**已连接**到 Mac 的外设（AirPods、Magic Keyboard、Apple Watch——连接后停止广播，普通 BLE 扫描器完全看不见），下方是周围**正在广播**的设备——基于公开广播帧直接解码识别为 `AirTag`、`Find My`、`iBeacon`、`Eddystone-URL`、`Tile`、`SmartTag`、`Google FMDN`、`小米 MiBeacon`、`RuuviTag`、`Swift Pair`、`iPhone`、`iPad`、`Mac`、`Apple Watch`、`HomePod`、`Apple TV`，告别满屏匿名的厂商代号墙。在任意视图（Wi-Fi / BLE / Bonjour / LAN）选中一行按 `Enter` 或 `i` 即可打开详情弹窗查看原始字段、解码载荷与 RSSI 历史曲线。
- **链路健康度。** 1 Hz 持续探测网关与外网锚点。`Link` 行直观输出 `gw 4 ms · 0% · WAN 14 ms · 0% · 抖动 2 ms`——即便 AP 信号高达 `-52 dBm`，上游路由器或运营商丢包也能一眼识破。
- **RF 环境扰动监测。** 按物理 AP 滚动计算 RSSI 标准差（`σ`），标定 `稳定` / `活跃`（运行 `diting calibrate` 后提供 `安静` 基线）。如实反映多径射频场是否发生扰动——只报相关性，绝不虚构因果。**不是** Wi-Fi 人员感知，边界说明见 [`docs/zh/explainers/wifi-sensing.md`](explainers/wifi-sensing.md)。
- **统一事件流。** 漫游、RF 扰动、延迟尖峰、丢包风暴、链路切换、无线威胁与 BLE / LAN / Bonjour 设备进出统一汇入环形缓冲区。TUI 内按 `m` 检索最近 1000 条，或用 `diting stream` / `diting capture` 输出标准 JSONL 事件流。

典型场景：你抱着笔记本从书房走到客厅，Mac 仍死死黏在五小时前关联的 `-75 dBm` 远端 AP 上，对三米外同 SSID 的 `-45 dBm` AP 视而不见。会议语音断续时，`diting` 直接标出当前绑定的物理 AP 与更优候选评分，按一下 `c` 即可自动循环开关网卡触发 macOS 重新关联到最强 BSSID。

## 菜单栏与 7x24 后台哨兵（`diting.app` 与 `diting daemon`）

日常守望网络无需一直开着终端窗口：

- **`diting daemon`（用户级 `launchd` 常驻服务）。** 执行 `diting daemon install` 即可在当前用户下注册并启动 `~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`（无需 `sudo` 或 root 权限）。守护进程在后台持续追踪链路切换、断网起止、局域网设备上下线、陌生设备驻留时长与 `diting-mobile` 加密指令同步，并将最新运行态原子写入 `~/.diting/daemon-status.json`（`0600`）。
- **`diting.app` 菜单栏浮窗。** 启动 `diting.app`（或在浮窗右上角设置抽屉开启**登录 Mac 时自动启动**）即可在 macOS 顶部菜单栏驻留克制、单色优先的原生 SwiftUI 浮窗（`408 pt`）：
  - 毫秒级（`< 50 ms`）直读进程内 CoreWLAN + `SCDynamicStore` 展示实时 Wi-Fi SSID 与一句话直白状态结论，并以单行低噪指标条（`信号 · 路由 · 外网 · N 台设备`）汇总状态——正常指标保持中性灰白，仅异常指标高亮；
  - **内联通知与启动设置抽屉**（顶栏铃铛图标）：一键切换提醒范围（默认 `仅重要`，可选 `仅安全` / `全部` / `关闭`）、临时免打扰（`暂停 1h` / `暂停 8h`）、独立开关 `Mac 桌面弹窗` 与 `手机远程推送`、不露裸探针 IP 且点击系统弹窗即可直达对应菜单栏抽屉的人话提醒，以及不中断运行态守护进程的**开机自启**开关（`--keep-running`）；
  - **最近 7 天稳定性摘要**：单色逐日趋势条、一句话断网归因下钻（自动排除带笔记本外出通勤离开 Wi-Fi 的时间段）与一键**复制报告**；
  - **菜单栏内联设备核查抽屉**：仅在家庭场景温和提示未确认设备（办公/公共网络零打扰），支持查看当前在线与最近 7 天设备、两步批量设为家庭基线及标记可疑终端；
  - **菜单栏内联历史活动与断网日志抽屉**：按 `全部 / 断网 / 网络 / 设备 / 安全` 分类与 `24h / 7d` 时间窗检索历史记录，告警行直接内联展示处置建议，支持关键词过滤与复制 Markdown；
  - **菜单栏内联房间隐私与路由体检**：融合后台守护进程热缓存 LAN/BLE 设备库与主动探测，自动区分自家已确认摄像头与陌生摄像头，排查可疑直连热点、分离防丢器与路由器暴露项（Telnet 等高危端口、UPnP 端口映射规则、NAT-PMP、DNS 劫持）并给出人话修复步骤与内网网关后台入口；
  - **零终端扫码配对手机与对端设备识别**：展开配对二维码、端到端加密展示已连接手机型号/名称与版本、检测中继可达性并随时开关**远程摄像头**隐私授权；
  - 一键启停/重启后台守护，或一键在终端拉起工程师 **TUI 面板**。
- **守护进程与 TUI 无缝共存。** 当后台 `daemon` 正在运行时打开终端 `diting` TUI，界面会自动识别 `~/.diting/daemon.lock` 并在顶栏提示 `守护进程：运行中`，同时自动静默 TUI 自身的重复推送与断网落盘，避免多进程序号竞争。
- **断网账本与 7 天网络周报（`diting outages` 与 `diting report` / TUI `w`）。** 每次 Wi-Fi 掉线、网关失联或运营商外网中断都会连同根因归类（`wifi` / `router` / `wan`）记录进 `~/.diting/diting-outages.jsonl`。在 TUI 内按 `w` 或执行 `diting report --days 7 --markdown`，即可生成包含 0–100 健康度评分、运营商 vs 路由器 vs Wi-Fi 责任占比、24 小时波动高发时段聚类与未确认新设备驻留明细的完整周报。

## 房间隐私与路由器安全体检（`diting checkup`）

入住酒店、民宿、进入会议室，或定期排查自家网络时，`diting checkup` 提供显式触发的四维安全巡检（终端可读报告用 `diting checkup`，机器集成用 `diting checkup --json`）：

1. **局域网隐藏摄像头与流媒体终端排查。** 扫描当前子网主机，发送 ONVIF WS-Discovery 探测，对常见摄像头 TCP 端口（`80`、`443`、`554`、`8000`、`8080`、`8554`、`37777` 等）做有界探测，并进一步通过 RTSP `OPTIONS` 握手与 HTTP 服务指纹核实真实网络摄像头与 NVR，区分普通电脑与视频采集设备。
2. **周边直连 Wi-Fi 偷拍热点扫描。** 识别未接入当前路由器、但正在附近广播点对点热点的常见针孔/电池摄像头 SSID 与厂商 OUI 特征。
3. **陌生蓝牙追踪器排查。** 从耳机、电脑等日常蓝牙设备中剥离出个人定位追踪器（`AirTag`、离群 `Find My` 配件、`SmartTag`、`Tile`、Google Find My Device 标签）及摄像头配网蓝牙信标。
4. **路由器网关只读安全审计。** 向默认网关查询 UPnP IGD 端口映射表与 NAT-PMP 暴露项，扫描网关暴露的高危管理端口（`21`、`23`、`7547` TR-069、`5555` ADB、`3389` 等），并通过随机域名 NXDOMAIN 对照可信公共 DNS 检测路由器 DNS 劫持。

**诚实的物理边界：** `diting checkup` 审计无线电与 IP 网络控制面。如果某台微型摄像头完全关闭了 Wi-Fi/蓝牙、仅往本地 SD 卡离线录像，它不会发出任何射频报文——高风险场所请务必结合肉眼光学镜头排查与红外补光检查。

## 手机双环境协同（`diting-mobile` 与 `diting companion`）

将桌面端 `diting` 与手机端 **diting-mobile** 配对后，手机既能远程看护家里的网络，又能随身扫描手机当前所在的网络：

- **双环境独立工作区（`本机 | 远端`）。** 轻点手机顶栏切换器即可在两套环境间干净重排底部导航栏（零灰置失效页签）：
  - **本机模式（调用手机自身传感器）：** BLE 近场信号寻物雷达（按信号冷热梯度找回 AirTag / 耳机）+ `follows_you` 跨地点反尾随告警、局域网扫描（回家连上同一 Wi-Fi 时自动融合桌面端完整 ARP 设备库）、Bonjour 服务透视，以及连接诊断（蜂窝/网卡状态、网关/外网探针、上下行测速与 Bufferbloat 评级、房间 Wi-Fi 死角打点实测）。
  - **远端模式（随时随地连接家中配对 Mac）：** 在公司或 5G 网络下实时查看家中 Mac 链路与守护状态、7 天网络稳定性与新设备周报卡片、持久化的家中完整 LAN 设备清单、跨网远程控制（触发 `checkup.run` 隐私网关体检、`lan.refresh` 重扫、`lan.wol` 远程唤醒局域网电脑、`lan.port_scan` 内网端口探测、修改设备备注与信任标记），以及按需开启的远程摄像头巡视。
  - **跨环境统一通知中心。** 默认按时间流混排 `[本机]` 与 `[远端]` 全部事件，无需来回切模式；抽屉内支持按来源（`全部 / 本机 / 远端`）、`仅告警`、事件类别、时间窗口与关键词组合过滤。
- **端到端加密（E2EE）。** 在 `diting.app` 菜单栏浮窗、TUI 按 `k` 或命令行 `diting companion pair` 生成配对二维码。256 位对称密钥**只存在于二维码中**（`diting-pair://v1?...`）；所有事件、设备快照、控制指令与相机画面均在本地经 libsodium XSalsa20-Poly1305（`secretbox`）加密封装。
- **零知识盲中继（`https://diting-relay.ccy.dev`）。** Cloudflare Worker + Durable Object WebSocket + D1 中继仅通过 `sha256(HMAC(key, "diting-companion/v1 relay-auth"))` 校验通道权限，只存储与转发密文，解绑通道立即写入 `410 Gone` 墓碑；APNs 推送默认采用 `opaque` 无内容门铃模式，由手机本地 Notification Service Extension 在设备端解密渲染通知正文（SSID、BSSID、IP、MAC 与设备名永不以明文经过 Cloudflare 或 Apple）。
- **诚实的边界。** 远端数据源是配对的那台 Mac：在保持唤醒的桌面 Mac（Mac mini、iMac 或接电源常开的 MacBook）上执行 `diting daemon install` 即可获得 7x24 家庭守护；笔记本合盖休眠期间远端采集会暂停，唤醒后自动恢复。

## 场景（`--scene SCENE`）

`diting` 根据当前所处环境自动调整蓝牙去噪门限与局域网主动探测礼仪：

| 场景 | 典型环境 | BLE 匿名出现门限 | LAN 主动探测 |
|---|---|---|---|
| `home`（默认） | 家庭 / 自有公寓 Wi-Fi | **5 s** —— 过滤单包幽灵闪现，保留真实短暂停留 | **默认开启** |
| `office` | 公司办公区、802.1X 企业网、高密多 AP | **15 s** —— 吸收 Apple Continuity 地址轮换底噪 | **默认开启** |
| `public` | 咖啡馆 / 酒店 / 机场 / 高铁公共 Wi-Fi | **30 s** —— 过滤高频流动路人 | **默认关闭**（按大写 `P` 弹单次确认框） |
| `audit` | 安全研究、实验室联调、全量取证排查 | **0 s** —— 记录每一条原始广播报文 | **默认开启** |

### 自动识别与 `scenes.yaml` 固定策略

未传 `--scene` 且未设 `DITING_SCENE` 时，`diting` 启动时仅读取本机关联状态完成确定性判定（不发任何外部探测包）：

1. 命中 `~/.config/diting/scenes.yaml`（支持按 `ssid` 或 `gateway_mac` 区分 `eduroam` 等同名网络）→ 采用锁定场景；
2. 当前连接为 WPA2 / WPA3 Enterprise（802.1X）认证，或最近一次扫描可见 `≥ 30` 个 BSSID → `office`；
3. 其余情况 → `home`（`public` 保持显式指定，避免被动状态下误判开放热点）。

```yaml
# ~/.config/diting/scenes.yaml（可从 scenes.example.yaml 复制）
networks:
  - ssid: HomeNet
    scene: home
  - ssid: CorpWiFi
    scene: office
  - gateway_mac: 14:51:7e:71:5a:1a
    scene: office
```

设置 `DITING_SCENE_QUIET=1` 可隐藏启动时 stderr 上的场景提示；单次运行可用 `--ble-presence-gate 0s` 覆盖蓝牙门限。

## 局域网设备识别

按 `n` 切到第四个视图（LAN），无需登录路由器后台即可盘点本地 `/24` 子网（设 `DITING_LAN_INVENTORY_WIDE=1` 可扩展至 `/22` 共 1022 台主机）：

- **三级 IEEE OUI 最长前缀匹配** —— 依次检索 MA-L（24 位）→ MA-M（28 位）→ MA-S（36 位）共约 5.7 万条离线厂商映射，连涂鸦、Aqara、Tapo、乐橙等仅注册 36 位子段的智能家居模组也能准确识别，并自动清洗冗长工商后缀（`NEW H3C TECHNOLOGIES CO., LTD` → `New H3C`）。
- **反向 DNS + 实时 Bonjour 交叉融合** —— 关联路由器 PTR 主机名与同 IP 下的 mDNS 服务记录（`_airplay._tcp`、`_hap._tcp`、`_smb._tcp`、`_ipp._tcp` 等）。
- **场景门控主动发现** —— 单播 NBNS 状态查询（`UDP 137`）、组播 SSDP `M-SEARCH`（`UDP 1900`）、mDNS 元服务枚举（`UDP 5353`）以及带安全加固的 UPnP `LOCATION` XML `friendlyName` / `modelName` 提取（严格校验内网源 IP 一致、禁重定向、防 XXE 注入）。
- **TTL 指纹与 12 类设备归类** —— 综合 ICMP TTL 操作系统分桶（`unix` 50–64 / `windows` 100–128 / `router` 200–255）、厂商、Bonjour 服务与 NBNS/UPnP 字段，自动归类为 `phone | tablet | laptop | desktop | tv | camera | smart-home | printer | nas | gaming | speaker | router`。
- **主机详情交互操作（选中行按 `Enter` 或 `i`）** —— 支持实时 ICMP 连通探测（`p`）、常见服务 TCP 端口扫描（`s`）、发送 Wake-on-LAN 魔术包唤醒主机（`w`），以及切换 `已确认 / 未确认` 信任标记（`t`）。首次发现未满 24 小时的设备自动标注 `[新]`。

在 `public` 公共网络场景下，主动探测默认关闭；在 LAN 面板按大写 **`P`** 会弹出带 2 秒防误触冷却的知情确认框，确认后仅执行**单轮**主动扫描（写入 `lan_active_probe_consented` 审计事件），随后立即恢复纯被动监听。

## 事后时序分析（`diting analyze`）

用 `diting --log` 记录交互会话，或用 `diting stream --sensors all --out cap.jsonl` / `diting capture start --name nightwatch --sensors all` 长期采集后，交给 `diting analyze` 复盘：

```bash
diting analyze diting-*.jsonl --since 30d
```

除单次会话的规则诊断与待办建议（`频繁的跨 AP 漫游`、`观察到真正的丢包`、`反复断开重连` 等）外，跨文件或长时段（`≥ 2 小时`）日志还会自动生成**时序与设备人口洞察**：

- **BLE 到达节律与停留分布** —— 识别每日峰谷时段，区分匆匆路过、短时逗留与常驻设备（`p50` / `p90`），全程按抗地址轮换的**稳定物理设备身份**去重计数（原理见 [`docs/zh/explainers/ble-identity.md`](explainers/ble-identity.md)）。
- **场景感知的非工作时段活动与跨信号共现** —— 自动标记办公区深夜异常活跃，或在丢包集中于人员到达高峰时提出空口争用假设与下一步验证窗口。
- **ASCII 密度图表与「静默语义」** —— 输出 24 小时柱状分布、7x24 `▁▂▃▄▅▆▇█` 星期×小时热力图、7 日滚动趋势、主要贡献源排行，以及明确的监听覆盖证明（严格区分「已持续探测且 0 尖峰」与「未开启该传感器」）。

### 一键生成 AI 深度解读简报（`--for-llm --anonymize`）

```bash
diting analyze diting-*.jsonl --since 30d --for-llm --anonymize
```

生成**单份**自包含 `./diting-analysis-for-llm-<时间戳>.md`（内置领域分析师提示词 + 术语表 + 完整报告）并**自动复制到系统剪贴板**——打开 Claude、ChatGPT、DeepSeek、Gemini 或 Kimi 直接 `⌘V` 即可获得模式聚类与假设排序（`--lang zh` 下提示词与报告全中文输出）。

- 粘贴到公网大模型前加上 `--anonymize`：SSID、BSSID、内网 IP、主机名、BLE 名称/标识与 LAN MAC 会全部替换为确定性句柄（`SSID_1`、`AP_1`、`IP_1`、`HOST_1`、`BLE_1`、`MAC_1`）；句柄与原值的对照表**只打印在你的本地终端**，绝不写入文件或剪贴板。
- 需要让模型下钻到逐秒原始事件时可加 `--raw`（配合 `--anonymize` 时会额外写出脱敏后的 `diting-raw-anonymized-<时间戳>.jsonl` 供作为附件上传）。

## 给 agent / 脚本调用

所有查询与控制子命令均采用 JSON 优先、自描述设计。先用 `diting capabilities --json` 发现完整命令契约：

```bash
diting capabilities --json | jq '.commands[].name'           # 枚举全部 19 个规范子命令
diting status --json | jq .connection.rssi_dbm               # 读取当前 RSSI（未关联时退出码为 1）
diting scan --wifi --ble --lan --mdns --json                 # 多传感器一次性快照
diting checkup --json | jq '{verdict, gateway_audit}'        # 房间隐私与网关安全结构化结论
diting troubleshoot zoom --json | jq .recommendations        # 场景化网络故障诊断建议
diting outages --days 7 --json | jq .uptime_pct              # 最近 7 天可用率与断网账本
diting history --since 24h --category outages --json         # 统一历史活动与断网时间线
diting devices --unconfirmed --json                          # 在线与最近 7 天设备核查与信任管理
diting notify --json                                         # 通知等级、免打扰、冷却间隔与通道开关
diting report --days 7 --json | jq '{score, grade, devices}' # 7 天稳定性评分与新设备摘要
diting daemon status --json                                  # 7x24 后台守护进程状态
diting stream --sensors all --duration 5m | jq -c 'select(.type=="roam")'
```

- **支持 `--json` 的命令：** `status` / `scan` / `analyze` / `replay` / `troubleshoot` / `checkup` / `outages` / `history` / `devices` / `notify` / `report` / `companion` / `daemon` / `capture` / `setup` / `update` / `capabilities` 均接受 `--json`；`stream` 与 `replay --json` 输出按行分隔的规范事件流 JSONL。
- **确定性契约：** `--json` 模式下 `stdout` 只输出纯净 JSON，横幅、场景提示与结构化错误（`{"error": "...", "code": N}`）一律走 `stderr`；无论 `--lang` 为何，JSON 键名恒为稳定英文；除非显式设置 `DITING_DEBUG=1`，否则绝不打印 Python traceback；退出码固定为 `0` 成功 · `1` 运行时/未关联错误 · `2` 参数用法错误。
- 完整调用范式见 [`docs/zh/agents.md`](agents.md)。

## 按键

| 键 | 作用 |
|-----|--------|
| `q` | 退出 TUI |
| `p` | 暂停 / 恢复轮询 |
| `r` | 立即触发重扫（仍受 CoreWLAN ~5 秒硬件限流约束） |
| `s` | 切换排序方式 —— Wi-Fi：按物理 AP ↔ 按信号强弱；Bonjour：按服务类型 ↔ 按主机 |
| `n` | 切换「附近」面板视图：Wi-Fi BSSID → BLE → Bonjour → LAN |
| `z` / `Esc` | 将「附近」列表面板全屏放大 / 还原（放大状态下按 `n` 切视图保持全屏） |
| `↑` / `↓` | 在当前列表中上下移动选中行 |
| `Enter` / `i` | 打开当前选中 Wi-Fi、BLE、Bonjour 或 LAN 行的详情弹窗 |
| `c` | Wi-Fi 视图：强制重漫游（自动循环开关 Wi-Fi，触发 macOS 重新关联最强 BSSID） |
| `j` | Wi-Fi 详情弹窗：加入当前查看的 SSID（已存网络走 Touch ID / 钥匙串确认；新个人网络弹出系统原生密码框） |
| `p` / `s` / `w` / `t` | LAN 主机详情弹窗：ICMP 连通探测（`p`）· TCP 端口探测（`s`）· Wake-on-LAN 唤醒（`w`）· 切换已确认信任态（`t`） |
| `P` | LAN 视图（仅 `public` 场景）：弹出带 2 秒冷却的单次局域网主动探测确认框 |
| `m` | 打开 / 关闭事件浏览器（按 `0`–`8` 按类别过滤；`Enter` / `→` 展开启动基线普查） |
| `w` | 打开 / 关闭 7 天网络健康与新设备周报弹窗 |
| `k` | 打开 / 关闭手机协同配对弹窗（`r` 重新生成配对 · `u` 解除配对 · `c` 开关远程摄像头） |
| `b` | 打开 / 关闭无线与网络术语速查手册（`Basics`） |
| `?` | 打开 / 关闭应用内帮助页 |

## 命令行速查

全部 19 个非 TUI 子命令 —— `status`、`scan`、`stream`、`calibrate`、`analyze`、`replay`、`troubleshoot`、`checkup`、`outages`、`history`、`devices`、`notify`、`report`、`companion`、`daemon`、`capture`、`setup`、`update`、`capabilities` —— 均可在无头模式下直接执行：

```bash
diting --lang zh                              # 强制中文启动 TUI（默认按 zh_CN 系统语言自动切换）
diting status [--json]                        # 打印当前 Wi-Fi 连接与权限快照后退出
diting scan [--wifi] [--ble] [--lan] [--mdns] [--duration 4s] [--json]
diting stream [--sensors wifi,latency,rf|all] [--duration 5m] [--out cap.jsonl] [--notify]
diting capture start --name watch --sensors all   # 启动后台命名抓取会话（list / status / tail / stop）
diting analyze [cap.jsonl ...] [--since 7d] [--for-llm] [--anonymize] [--raw] [--json]
diting replay cap.jsonl [--type roam,loss_burst] [--no-delay] [--json]
diting troubleshoot <zoom|slow|roam> [--log cap.jsonl] [--json]
diting checkup [--no-ports] [--no-wifi] [--no-ble] [--no-gateway] [--json]
diting outages [--days 7] [--raw] [--json]    # 查询最近 N 天 Wi-Fi / 网关 / 外网断网记录与可用率
diting history [--since 7d] [--category all|outages|network|devices|security] [--search Q] [--markdown] [--json]
diting devices [list|trust|flag|reset|trust-active] [ID] [--unconfirmed] [--active] [--alias NAME] [--json]
diting notify [status|mode|snooze|resume|desktop|mobile|cooldown|category|quiet-hours] [--json]
diting report [--days 7] [--markdown] [--json]    # 生成 7 天网络稳定性评分、故障归因与新设备驻留周报
diting daemon <install|uninstall|start|stop|restart|status|logs> [--json]
diting companion <pair|status|unpair|camera> [--relay URL] [--json]
diting calibrate [--duration 300]             # 采集 5 分钟空房间 RSSI 基线写入 ./diting-baseline.json
diting setup [--json]                         # 引导或校验 macOS 定位 / 蓝牙 / 通知权限状态
diting update [--check] [--json]              # 检查或升级到最新发布版本
diting capabilities [--json]                  # 输出 CLI 自描述机器清单
```

早期动词别名（`once` → `status`、`watch` / `monitor` → `stream`）仍保持兼容转发，并在 `stderr` 打印一行迁移提示。

## 配置

### AP 空间别名（`aps.yaml`，可选）

零配置下，`diting` 会自动将同一台物理 AP 的多个射频聚簇为 `?40:fe:95` 形式的标签。若希望在列表和漫游事件中看到空间位置名（如 `2F-客厅 (5G)` 与 `[同 AP 切频段 2F-客厅: 5G → 2.4G]`），可在 `~/.config/diting/aps.yaml` 放置配置文件（示例见 [`aps.example.yaml`](../../aps.example.yaml)）：

```yaml
aps:
  - name: 1F-书房
    mgmt_mac: 40:fe:95:8a:3c:07
  - name: 2F-客厅
    mgmt_mac: 40:fe:95:8a:3c:54
```

从无线控制器后台（Ubiquiti、Aruba、H3C、Cisco、华硕 Mesh 等）复制每台 AP 的管理 MAC，`diting` 会自动按末字节 `+8` 窗口归并各频段 BSSID；极少数随机化射频 MAC 的型号可通过 `radio_overrides` 显式绑定。

### 环境变量

| 变量 | 默认值 | 作用 |
|---|---|---|
| `DITING_LANG` | 自动嗅探 | 界面语言（`en` 或 `zh`），等价于 `--lang`。 |
| `DITING_CONFIG_DIR` | `~/.config/diting`（`$XDG_CONFIG_HOME/diting`） | `aps.yaml`、`scenes.yaml`、`notifications.json`、`diting-familiarity.json`、`diting-companion.json` 的默认目录（不存在时兼容回退当前工作目录同名文件）。 |
| `DITING_STATE_DIR` | `~/.diting` | 运行态目录：存放 `daemon-status.json`、`daemon.lock`、`diting-outages.jsonl`、`capture` 会话与滚动守护日志。 |
| `DITING_INVENTORY` | `~/.config/diting/aps.yaml` | 显式指定 `aps.yaml` 路径。 |
| `DITING_SCENES_FILE` | `~/.config/diting/scenes.yaml` | 显式指定 `scenes.yaml` 路径；`DITING_SCENE` 可直接强制指定当前场景。 |
| `DITING_HELPER` | 自动按序查找 | 显式指定 `diting.app`（或旧版 `diting-tianer.app`）路径。查找顺序：`<仓库>/helper/diting.app` → `/Applications/diting.app` → `~/Applications/diting.app` → `~/Library/Application Support/diting/diting.app`。 |
| `DITING_SCAN_INTERVAL` | `7` | Wi-Fi 扫描间隔秒数（下限 `3`；CoreWLAN 在 ~5 秒内有系统级限流）。 |
| `DITING_LATENCY_WAN_TARGET` | `scutil --dns` 首条非网关 DNS | 显式指定外网延迟探测目标 IP（例如网络允许时可设为 `1.1.1.1`）。 |
| `DITING_LAN_INVENTORY_WIDE` | 未设置 | 设为 `1` 时将局域网扫描范围从 `/24`（254 台）扩展至 `/22`（1022 台）。 |
| `DITING_LAN_PROBE` | 跟随当前场景 | 设为 `0` 或 `1` 时忽略场景默认值，强制关闭或开启 LAN 主动探测（NBNS / SSDP / mDNS-meta）。 |
| `DITING_LAN_UPNP_FETCH` | `1` | 设为 `0` 时保留 SSDP `M-SEARCH`，但跳过后续 UPnP `LOCATION` XML 拉取。 |
| `DITING_COMPANION` | 未设置 | 设为 `0`（或传 `--no-companion`）可在不解绑的前提下临时暂停本次运行的手机推送。 |
| `DITING_COMPANION_RELAY` | `https://diting-relay.ccy.dev` | 覆盖 `diting companion pair` 使用的盲中继服务地址。 |
| `DITING_COMPANION_STATE` | `~/.config/diting/diting-companion.json` | 显式指定 `0600` 手机配对密钥文件路径（配同目录 `.seq` 序号游标）。 |
| `DITING_COMPANION_PUSH_PRIVACY` | `opaque` | APNs 推送门铃隐私级别：`opaque` 仅发无明文类别门铃并由手机本地解密；`summary` 显式开启单行明文推送摘要。 |
| `DITING_INSTALL_MIRROR` | `auto` | 安装脚本与 `diting update` 的镜像策略：`auto`、`ghproxy`、`github` 或 `https://自定义代理/`。 |
| `DITING_DEBUG` | 未设置 | 设为 `1` 时在 CLI 未预期异常处打印完整 Python traceback 供调试。 |

## macOS 注意事项

- **`(隐藏)` 与 `(已遮蔽)` 的区别。** `(隐藏)` 是路由器主动开启了 802.11 隐藏 SSID 位，BSSID、信道、信号强度与加密方式仍完全可见；`(已遮蔽)` 则表示 `diting.app` 尚未获得 macOS「定位服务」权限，运行 `diting setup` 授权后即可恢复真实 SSID 与 BSSID。
- **`Tx Rate` 与 `Max Link Speed` 可能不一致。** 两者取自不同的 CoreWLAN 接口（实时帧聚合速率 vs 当前协商 PHY/MCS 理论上限），并不保证「当前速率 ≤ 最大速率」。
- **诊断建议是指引，而非 Apple 内部漫游算法。** 信道推荐与漫游评分基于最近一次扫描可见的 BSSID 计算，请将其视作「下一步排查方向」的线索。
- **BLE 隐私地址轮换与有效距离。** 现代手机、手表与防丢器约每 15 分钟轮换一次蓝牙地址，且 macOS CoreBluetooth 仅暴露主机侧 UUID 而非底层蓝牙 MAC。`diting` 对明确重复项做保守合并（`(合并 N)`），基于不可轻易伪造的广播载荷锚点推导跨轮换稳定身份（[`docs/zh/explainers/ble-identity.md`](explainers/ble-identity.md)），绝不主动连接私有 GATT 服务去刺探具体手机子型号。
- **已连接蓝牙外设信号列显示 `—`。** 对正在工作的音频或键鼠连接调用 `readRSSI()` 会干扰活跃链路，因此「已连接」分区刻意只展示设备与服务，不注入额外射频轮询。
- **Tier 0 RF 扰动监测 ≠ Wi-Fi 人员感知。** macOS 不开放 802.11 信道状态信息（CSI）。`Environment` 行反映的是滚动 RSSI 方差（`稳定` / `活跃` / `安静`），绝不声称人数统计、姿态识别或呼吸检测（[`docs/zh/explainers/wifi-sensing.md`](explainers/wifi-sensing.md)）。

## 名字由来

**谛听（diting）** 是中国佛教传说中地藏王菩萨的坐骑神兽，伏耳贴地，能闻十方一切声、辨世间真伪。你的 Mac 桌前同样有一片小小的十方——Wi-Fi 射频切换、蓝牙信标低语、上游链路暗自丢包——只是系统平时从不替你转述。

*（早期版本曾将持有系统权限的辅助包独立命名为 **天耳 / `diting-tianer.app`**，取自佛家六神通之「天耳通」；自 v3 起，这只传感器之耳已与 macOS 菜单栏控制中心融合为统一的 **`diting.app`**。）*

## 文档索引

| 文档 | 内容范围 |
|---|---|
| [`docs/zh/architecture.md`](architecture.md)（[English](../architecture.md)） | 六端面产品架构蓝图（`CLI` / `TUI` / `Daemon` / `Menu Bar` / `Relay` / `Mobile`）与跨仓加密协议边界 |
| [`docs/zh/agents.md`](agents.md)（[English](../agents.md)） | Agent 与自动化调用指南：`capabilities --json`、`stdout`/`stderr` 契约、退出码与 `jq` 范式 |
| [`docs/zh/DEVELOPMENT.md`](DEVELOPMENT.md)（[English](../../DEVELOPMENT.md)） | 本地开发环境、`make check` 全量门禁、中英双语纪律、BSSID 聚簇原理与跨仓协议同步 |
| [`docs/zh/workflow.md`](workflow.md)（[English](../workflow.md)） | OpenSpec 2.x 规范驱动工作流、分支规则、缺陷防控与举一反三纪律、同 PR 归档规范 |
| [`docs/zh/RELEASE.md`](RELEASE.md)（[English](../RELEASE.md)） | 发版流水线、Developer ID 签名与 Apple 公证、Homebrew Tap 自动发布与结构化发版测试报告模板 |
| [`docs/zh/TESTING.md`](TESTING.md)（[English](../../tests/TESTING.md)） | 权威测试方案：OpenSpec 需求与自动化回归防线映射表 |
| [`docs/zh/HELPER.md`](HELPER.md)（[English](../../helper/README.md)） | `diting.app` 菜单栏与 macOS TCC 权限包内部机制、子命令协议与 802.11 Beacon IE 字段 |
| [`relay/README.md`](../../relay/README.md) | Cloudflare Worker + Durable Object WebSocket + D1 + APNs 盲中继部署与安全契约 |
| [`SECURITY.md`](../../SECURITY.md) | 密钥与本地隐私存储边界、凭据轮换流程、盲中继保证与主动探测 SSRF/XXE 防护 |
| [`docs/TROUBLESHOOTING.md`](../TROUBLESHOOTING.md) | 高频工程踩坑与确定性排查手册 |
| [`docs/zh/explainers/wifi-sensing.md`](explainers/wifi-sensing.md)（[English](../explainers/wifi-sensing.md)） | 从 Tier 0 RSSI 方差到 CSI 感知的能力阶梯——`diting` 刻意不声称什么 |
| [`docs/zh/explainers/ble-identity.md`](explainers/ble-identity.md)（[English](../explainers/ble-identity.md)） | 如何在蓝牙隐私地址轮换下推导稳定的物理设备身份 |
| [`docs/zh/explainers/lan-inventory-arp.md`](explainers/lan-inventory-arp.md)（[English](../explainers/lan-inventory-arp.md)） | ARP、三级 OUI、Bonjour、NBNS、SSDP/UPnP 与 TTL 分层设备识别设计 |

## 路线图

已交付里程碑（四视图 TUI、`diting.app` 原生菜单栏、`diting daemon` 7x24 后台哨兵、7 天网络健康周报、`diting checkup` 摄像头/追踪器/路由器安全体检、`diting troubleshoot`、`diting replay` 以及双环境 `diting-mobile` 端到端加密协同）详见 [`docs/zh/CHANGELOG.md`](CHANGELOG.md)（[English](../../CHANGELOG.md)）。后续演进方向：

- **近期**
  - **指定 BSSID 关联（Pin-a-BSSID）。** 扩展 Wi-Fi 详情页 `j` 动作，支持在同 SSID 多台 AP 间显式锁定某一具体 BSSID 连接，无需走动即可完成多吸顶 AP 的 A/B 对比测试。
  - **保守型自动漫游模式。** 可选开启：当同 SSID 更优候选持续稳定领先 `≥ +12 dB` 且当前无实时音视频流量时，自动完成无感重选。
  - **TUI 内置多小时趋势条。** 直接复用后台 `daemon` 滚动日志，在终端内渲染过去数小时的 RSSI、网关/外网 RTT 与信道利用率曲线。
- **中期**
  - **macOS Continuity / 个人热点 / iCloud 专用代理状态诊断。** 当 AWDL、热点回传或 Private Relay 导致路由与延迟异常时，在诊断面板直接给出归因。
  - **蜂窝与联动 iPhone 信号状态。** 在支持蜂窝或连接 iPhone 热点时展示运营商、制式与信号强度。
  - **Linux `nl80211` 后端。** 基于 `nl80211` / BlueZ / `/proc/net/arp` 实现 `WiFiBackend`，让树莓派或软路由等无头 Linux 主机也能直接运行 `diting daemon` 与 `diting stream`。
- **远期**
  - **专用常驻边缘探针与硬件辅助室内感知。** 通过 Bonjour / 加密中继联动小型 Linux + ESP32/CSI 固定节点，补齐监听模式（Monitor Mode）空口抓包与 Tier-3+ 硬件级室内存在感知（[`docs/zh/explainers/wifi-sensing.md`](explainers/wifi-sensing.md)）。

## 致谢

- **IEEE OUI 注册表**（MA-L 24 位、MA-M 28 位、MA-S 36 位）与 **Bluetooth SIG 官方分配号库**驱动了本地离线厂商与广播协议解析（`src/diting/data/`，发布前经 `scripts/refresh_ouis.py` 刷新）。

## 许可协议

MIT。见 [`LICENSE`](../../LICENSE)。
