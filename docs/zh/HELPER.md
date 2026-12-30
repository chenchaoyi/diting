<sub>[English](../../helper/README.md) · **中文**</sub>

# diting.app（菜单栏与 macOS TCC 权限包）

统一的原生 Cocoa `.app`（`CFBundleIdentifier = dev.ccy.diting.desktop`，
可执行文件 `diting-app`），同时承担两类职责：

1. 提供轻量级 **macOS 菜单栏**控制中心（`NSStatusItem`），可查看并启停
   `diting daemon`、切换开机自启、控制手机协同远程摄像头、一键在终端打开
   TUI / 网络与隐私体检，以及随时唤起权限引导窗口；
2. 统一持有 macOS「定位服务」「蓝牙」「摄像头」与「通知」TCC 授权，供
   `diting` CLI、TUI 与 `diting daemon` 读取未隐藏的 Wi-Fi SSID/BSSID 与
   BLE 广播（`_helper.find_helper()` 优先解析 `diting.app`，并无缝向后兼容
   旧版 `diting-tianer.app`）。

## 为什么需要它

macOS 14.4+ 把 CoreWLAN 的 `bssid()` / `ssid()` 隐藏成 None，除非
调用进程属于一个被授予「定位服务」权限的 `.app` 包。CoreBluetooth
的 `CBCentralManager` 同样要求进程具备 `NSBluetoothAlwaysUsage
Description` 入口，否则永远进不了 `.poweredOn`。从终端启动的 CLI
工具两项都拿不到 —— `diting` 主进程通过 SCDynamicStore 旁路绕开了
Wi-Fi *当前连接* 的限制，但邻居列表没有等价旁路，BLE 完全没有旁路。
这个 `.app` 是规范的解法：用一个真实的 `.app` 注册到 TCC，一次性授予
两项权限，bundle 的 CLI 子进程就会同时继承 CoreWLAN 与 CoreBluetooth
的信任。

## 构建

需要 Swift 5.9+（Xcode 命令行工具或完整 Xcode）。

```bash
cd helper
./build.sh
```

产出 `helper/diting.app`（可通过 `DITING_CODESIGN_IDENTITY` 指定签名身份，默认 `-`）。

## 安装

把 `build.sh` 产出的 `helper/diting.app` 留在原位，启动一次即可：

```bash
open helper/diting.app
```

首次启动会在菜单栏驻留图标并弹出权限引导窗口（定位服务 → 蓝牙 → 通知），逐一点
Allow 后窗口自动收起，菜单栏保持运行。

> 早期文档建议把 `.app` 移到 `/Applications/`，**现在不再推荐**。
> TCC 按 cdhash 记录授权，移动包到新路径会创建一个新的 TCC 主体
> 让你重新授权一次。**就地构建、就地授权、就地运行**最省事。

如果确实想装到别处，用环境变量
`DITING_HELPER=/full/path/to/diting-tianer.app` 显式指定路径。

## diting 如何找到它

`MacOSWiFiBackend` 在构造时通过 `src/diting/_helper.py:find_helper`
按以下顺序解析辅助进程位置：

1. `DITING_HELPER` 环境变量（指向 `.app` 包或其二进制）
2. `helper/diting-tianer.app`（本仓库内推荐位置 —— `build.sh`
   就地产出，`open` 一下授权即可）
3. `/Applications/diting-tianer.app`（兼容此指引变更前已经
   移动过去的用户）
4. `~/Applications/diting-tianer.app`（同上）

找到之后，`scan()` 会执行 `<binary> scan` 并解析一份未隐藏的网络
JSON 文档。如果找不到或子进程失败，backend 会回落到直接调用
CoreWLAN —— 仍能拿到 RSSI / 信道 / 频段，但 macOS 26 在没有授权时
SSID / BSSID 仍被隐藏。

## 同一二进制的三种角色

```bash
diting-tianer            # GUI：同时请求「定位服务」与「蓝牙」并停留
diting-tianer scan       # CLI：输出一份 CoreWLAN 扫描的 JSON 文档后退出
diting-tianer ble-scan   # CLI：流式输出 CoreBluetooth 广告 JSONL，直到 SIGTERM
```

第一种是用户在 Finder 里双击 `.app` 时执行的形态。第二种是
`MacOSWiFiBackend` 在 Python 里 spawn 出来扫一次 Wi-Fi 列表的形态。
第三种是 `diting.ble.BLEPoller` 长期挂着的子进程：每个广告事件
就是 stdout 上的一行 JSON 对象，Python 侧逐行读取。

TCC 按 bundle 而不是按二进制路径鉴权，三种调用形态都会继承同一份
权限授予。

## Info.plist 里的权限

bundle 声明了两项 TCC 入口：

- `NSLocationUsageDescription` /
  `NSLocationWhenInUseUsageDescription` —— 让 CoreWLAN 在扫描列表
  里返回未隐藏的 SSID / BSSID。
- `NSBluetoothAlwaysUsageDescription`（0.5.0 新增）—— 让
  `CBCentralManager` 进入 `.poweredOn` 并开始触发
  `centralManager(_:didDiscover:advertisementData:rssi:)` 回调。

两项都在 GUI 模式启动时一并请求；每个弹窗点一次 Allow，两个 CLI
子命令都能用。

## ble-scan 输出格式

每行一个 JSON 对象（不外包数组、无尾随逗号），方便 Python 侧逐行
读取。流里交替三种行：

**Schema-4 广告行（每个广告事件的原始透传）：**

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

辅助进程只透传 CoreBluetooth 原始广播字段（`manufacturer_id`、
`manufacturer_hex`、`service_uuids`、`service_data`、`tx_power_dbm`、
`solicited_service_uuids`、`overflow_service_uuids`），不再在 Swift
中维护重复的协议分类器。Python 侧 `diting.ble.detect_advertisement()`
作为唯一权威分类源产出 `type`（`iBeacon`、`AirTag`、`Find My target`、
`Eddystone*`、`Tile`、`SmartTag`、`Swift Pair`）与 `device_class`
（`iPhone`、`iPad`、`Mac`、`Apple TV`、`HomePod`、`Apple Watch`），
同时仍向后兼容旧版 schema-3 helper 附带的 `type` / `device_class`。

**Schema-3 已连接外设行**（每 ~5s 一轮，对每个由
`retrieveConnectedPeripherals` 返回的外设输出一行，跨服务去重）：

```json
{
  "ts": "2026-05-06T12:34:56.789Z",
  "connected": true,
  "id": "AA000000-1111-2222-3333-444455556666",
  "name": "Magic Keyboard",
  "service_uuids": ["1812", "180F"]
}
```

厂商 / `device_class` / `type` 刻意不填 ——
`retrieveConnectedPeripherals` 给的元数据远比一次新鲜广告少。RSSI
也不报告（我们刻意不对活动连接调用 `readRSSI()`）。

**Schema-3 已连接快照哨兵**（每轮快照结束输出一次，紧跟在每外设行
之后）：

```json
{
  "ts": "2026-05-06T12:34:56.789Z",
  "connected_snapshot": true,
  "count": 2,
  "ids": ["AA000000-...", "BB000000-..."]
}
```

Python 侧用它来剪掉两轮快照之间断开的外设 —— 用户刚关掉的 Magic
Keyboard 会出现在某一轮的 `ids` 里、在下一轮缺席，这正好是把它从
「已连接」段移除的信号。

权限被拒绝时，stdout 上会输出一行 `{"error": "..."}` 并以退出码 3
结束，让 Python 侧能区分「没授权」、「还没收到设备」、「子进程崩了」
三种情况。

Wi-Fi `scan` 载荷的 `schema` 字段在 v0.6.0 从 `2` 升到 `3`，让
Python 侧能在 spawn BLE 子进程之前就知道这个 bundle 是否支持 BLE。

## Wi-Fi 扫描 IE 字段（v0.7.0+）

schema-3 `scan` 载荷的每条网络行新增最多五个字段，从 AP 的 beacon
information element 解析得到。每个字段只在对应 IE 出现时才输出，
所以 v2 形态消费者 + 仅有部分 IE 的行（这条 AP 没广告该 IE）依然
能解析。

```json
{
  "ssid": "Office-WiFi",
  "bssid": "aa:bb:cc:11:22:53",
  ...
  "bss_load_pct": 78,
  "bss_station_count": 12,
  "supports_802_11r": true,
  "supports_802_11k": true,
  "supports_802_11v": true
}
```

| 字段 | IE | 含义 |
|---|---|---|
| `bss_load_pct` | Element ID 11（BSS Load） | 信道利用率百分比。规范里那条「你的 AP 利用率 78%」诊断语就是这一字节归一化（0..255 → 0..100）来的。 |
| `bss_station_count` | Element ID 11（BSS Load） | 已关联终端数（uint16，小端）。 |
| `supports_802_11r` | Element ID 54（Mobility Domain） | 这个 IE 出现就代表支持 802.11r（Fast BSS Transition）。 |
| `supports_802_11k` | Element ID 70（RM Enabled Capabilities） | 这个 IE 出现就代表支持 802.11k（Radio Measurement）。 |
| `supports_802_11v` | Element ID 127（Extended Capabilities）第 19 位 | BSS Transition Management —— 「支持 v」最常指的就是这个。 |

Python 侧的 `ScanResult` 数据类把它们加成 `int | None` /
`bool | None` 的 slot，默认 `None`。所以哪怕将来某个 schema-3 的
旧 helper *不* 输出这些 IE 字段，也仍然兼容 v0.7.0 的 Python TUI。
