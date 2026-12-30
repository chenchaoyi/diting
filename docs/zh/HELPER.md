<sub>[English](../../helper/README.md) · **中文**</sub>

# diting.app（macOS 菜单栏与 TCC 传感器权限包）

统一的原生 Cocoa / SwiftUI 应用包（`CFBundleIdentifier = dev.ccy.diting.desktop`，可执行文件 `diting-app`），集两项核心职责于一体：

1. **轻量级 macOS 菜单栏控制中心（`NSStatusItem`）** —— `408 pt` 暗色仪器浮窗：毫秒级进程内 Wi-Fi 状态 + `kqueue` 实时同步的网关/外网健康度、7 天网络稳定性评分与趋势线、菜单栏内联四维房间隐私与路由安全体检、零终端内联 `diting-mobile` 扫码配对、`diting daemon` 启停与**开机自启**开关、远程摄像头隐私开关，以及一键拉起工程师 `TUI` 终端面板；
2. **macOS TCC 权限宿主与无头传感器边车** —— 一次性持有 macOS **定位服务**、**蓝牙**、**摄像头**与**通知**四项 TCC 授权，使 `diting` CLI、TUI 与 `diting daemon` 均可读取未遮蔽的 Wi-Fi SSID/BSSID、流式采集原始 BLE 广播、发送带 `diting` 图标的系统通知，并在用户显式开启时提供加密远程摄像头画面。

> **权威规范**：子进程调用协议、schema 版本与 TCC 退出码契约定义在 [`openspec/specs/macos-helper/spec.md`](../../openspec/specs/macos-helper/spec.md)。

## 为什么必须使用 `.app` 包

在 macOS 14.4+ 上，除非调用进程归属于已获「定位服务」授权的 `.app` 包，否则 CoreWLAN 会将扫描结果中的 `ssid()` 与 `bssid()` 全部遮蔽为 `nil`；CoreBluetooth 也同样要求 `.app` 声明 `NSBluetoothAlwaysUsageDescription` 才能进入 `.poweredOn`。终端直接启动的纯命令行程序无法进入系统隐私授权列表。通过注册单一签名的 `diting.app` 并由 Python 调用其无头子命令，即可在一套用户授权下同时支撑 CLI、TUI、后台守护与菜单栏。

## 编译与签名

需要 Swift 5.9+（macOS 13+ 上的 Xcode 命令行工具或完整 Xcode）：

```bash
make helper
# 或直接执行：
cd helper && ./build.sh
```

`build.sh` 在原地生成 `helper/diting.app`（设 `DITING_HELPER_UNIVERSAL=1` 时编译 `arm64 + x86_64` universal2 双架构包）。`scripts/resolve_sign_id.py` 会自动检测钥匙串中的 `"Developer ID Application: ..."` 证书并以 Hardened Runtime（`helper/diting.entitlements`）完成签名，保证重编与升级后 TCC 授权不丢失；无开发者证书的贡献者环境可传 `DITING_ALLOW_ADHOC=1` 或自动回退至 ad-hoc 签名。

## 启动与首次权限引导

```bash
open helper/diting.app
# 或通过 CLI 统一引导：
uv run diting setup
```

启动后 `diting.app` 会在顶部菜单栏驻留图标，并按顺序逐一引导尚未授权的系统权限（定位服务 → 蓝牙 → 通知；摄像头权限默认绝不请求，仅在用户主动开启远程摄像头时按需触发）。

## 查找优先级（`src/diting/_helper.py:find_helper`）

在每一级搜索目录中，`diting` 均优先查找新版 `diting.app`（`Contents/MacOS/diting-app`），并无缝向后兼容旧版 `diting-tianer.app`：

1. `DITING_HELPER` 环境变量（显式指向 `.app` 包或内部可执行文件）
2. `<仓库根目录>/helper/diting.app`（回退 `helper/diting-tianer.app`）—— 确保源码开发执行 `uv run diting` 时始终优先命中本地刚编译的包
3. `/Applications/diting.app`（回退 `/Applications/diting-tianer.app`）—— Homebrew Cask 标准安装路径（`brew install --cask chenchaoyi/tap/diting`）
4. `~/Applications/diting.app`（回退 `~/Applications/diting-tianer.app`）
5. `~/Library/Application Support/diting/diting.app`（回退 `diting-tianer.app`）—— `curl` 一键脚本标准安装路径

## 同一二进制的菜单栏模式与无头子命令

```bash
diting-app                         # GUI：单实例菜单栏浮窗 + TCC 权限引导（持有 ~/.diting/menubar.lock 文件锁）
diting-app scan                    # CLI：经 LaunchServices 归属输出一份 CoreWLAN 扫描 JSON（schema 3 + 802.11 IE）
diting-app connection              # CLI：输出当前已关联网卡的 SSID / BSSID / 信道 / 国家码 JSON
diting-app associate               # CLI：经 Touch ID / 钥匙串或系统原生密码框关联指定 SSID
diting-app ble-scan                # CLI：流式输出 CoreBluetooth schema-4 原始广播与已连接快照 JSONL，直至收到 SIGTERM
diting-app camsnap                 # CLI：按需抓取单帧 JPEG JSON（{fmt, w, h, b64}）
diting-app camstream               # CLI：在活跃远程查看会话期间流式输出 JPEG 帧 JSONL
diting-app notify --title T --body B   # CLI：以 diting 应用身份发送系统通知中心横幅
diting-app location-status         # CLI：只读探测定位权限（退出码：0 已授权，3 已拒绝，4 未决定，5 受限）
diting-app bluetooth-authorization # CLI：只读探测蓝牙授权状态（退出码约定同上）
diting-app bluetooth-status        # CLI：校验蓝牙射频与权限均已就绪（.poweredOn 退出 0）
diting-app notification-status     # CLI：只读探测系统通知授权状态
```

无头子命令不会抢占菜单栏单实例文件锁，因此菜单栏常驻应用、`diting daemon`、交互式 TUI 与一次性 `diting scan` 可以完全并发运行。

## `Info.plist` 声明的四项系统权限

- `NSLocationUsageDescription` / `NSLocationWhenInUseUsageDescription` —— 解锁 CoreWLAN 扫描列表中的真实 SSID 与 BSSID；
- `NSBluetoothAlwaysUsageDescription` —— 启用 CoreBluetooth 广播扫描与已连接外设枚举；
- `NSCameraUsageDescription` —— 供配对 `diting-mobile` 按需查看远程摄像头（默认关闭）；
- `UNUserNotificationCenter` —— 发送带 `diting` 品牌图标的本地告警横幅（`notify` 子命令）。

## `ble-scan` JSONL 输出协议

每行一个 JSON 对象，交替输出三类记录：

1. **Schema-4 原始广播行** —— 原样透传 CoreBluetooth 广播载荷（`id`、`name`、`rssi_dbm`、`is_connectable`、`service_uuids`、`manufacturer_id`、`manufacturer_hex`、`service_data`、`tx_power_dbm`、`solicited_service_uuids`、`overflow_service_uuids`），由 Python 侧 `diting.ble.detect_advertisement()` 与 `diting.decoders` 作为唯一权威解码源完成协议与设备类型识别：
   ```json
   {
     "ts": "2026-05-06T12:34:56.789Z",
     "id": "550E8400-E29B-41D4-A716-446655440000",
     "name": "AirPods Pro",
     "rssi_dbm": -52,
     "is_connectable": true,
     "service_uuids": ["180D", "1812"],
     "manufacturer_id": 76,
     "manufacturer_hex": "4c0010051118a391",
     "service_data": {"FEAA": "10aa00abcdef"},
     "tx_power_dbm": -22
   }
   ```
2. **已连接外设行**（每 ~5 秒通过 `retrieveConnectedPeripherals` 枚举一次，刻意不调用会干扰音频/键鼠链路的 `readRSSI()`）：
   ```json
   {"ts": "2026-05-06T12:34:56.789Z", "connected": true, "id": "AA000000-...", "name": "Magic Keyboard", "service_uuids": ["1812", "180F"]}
   ```
3. **已连接快照哨兵行**（标记单轮枚举结束，供 Python 侧精确移除刚断开连接的外设）：
   ```json
   {"ts": "2026-05-06T12:34:56.789Z", "connected_snapshot": true, "count": 1, "ids": ["AA000000-..."]}
   ```

当蓝牙权限被拒绝时，`ble-scan` 输出单行 `{"error": "..."}` 并以退出码 `3` 结束。

## Wi-Fi `scan` 802.11 Beacon IE 扩展字段

`diting-app scan`（schema `3`）在 AP 广播包含对应信息元素（IE）时，按需附带以下 5 个字段：

| 字段 | 802.11 IE | 含义 |
|---|---|---|
| `bss_load_pct` | Element ID 11（BSS Load） | 归一化为 `0..100`% 的 AP 信道利用率 |
| `bss_station_count` | Element ID 11（BSS Load） | 当前关联到该射频的终端数量（`uint16` 小端） |
| `supports_802_11r` | Element ID 54（Mobility Domain） | 支持 802.11r 快速漫游（FT） |
| `supports_802_11k` | Element ID 70（RM Enabled Capabilities） | 支持 802.11k 无线资源测量（RRM） |
| `supports_802_11v` | Element ID 127 第 19 位（Extended Capabilities） | 支持 802.11v BSS 过渡管理（BTM） |
