<sub>[English](../agents.md) · **中文**</sub>

# 给 agent 的 diting 指南

`diting` 的命令行是专为 AI Agent 与自动化脚本设计的接口面。所有读取与控制动词均遵循 JSON 优先原则——`stdout` 只输出纯净 JSON，人类提示与结构化错误一律走 `stderr`，退出码严格确定，无需抓取 `--help` 文本或解析终端表格。

裸跑 `diting` 会打开面向人类工程师的交互式 TUI；下文全部面向自动化调用者。

## 先发现命令契约

```bash
diting capabilities --json
```

返回直接由 CLI 注册表（`src/diting/cli/registry.py`）生成的自描述清单，永不与真实参数漂移：

```json
{
  "schema_version": 1,
  "exit_code_convention": {"0": "success", "1": "runtime error", "2": "usage error"},
  "deprecated_aliases": {"once": "status", "watch": "stream", "monitor": "stream"},
  "commands": [
    {
      "name": "status",
      "summary": "print the current connection + permission snapshot and exit",
      "output": "json-object",
      "exit_codes": {"0": "associated", "1": "not associated", "2": "usage error"},
      "flags": [{"name": "--json", "type": "bool", "default": false, "repeatable": false}]
    }
  ]
}
```

`commands[].output` 取值为 `json-object`（`stdout` 输出单个 JSON 对象）、`json-lines`（按行分隔的规范 JSONL 流）或 `text`。若未来 `schema_version` 递增，请先重新读取该清单再绑定字段。

## 全部 18 个规范子命令

| 命令 | `--json` / 流输出格式 | 用途 |
|---|---|---|
| `diting status [--json]` | `json-object` | 一次性读取当前 Wi-Fi 关联与权限快照（未关联时退出码为 `1`，JSON 结构仍完整） |
| `diting scan [--wifi] [--ble] [--lan] [--mdns] [--duration D] [--json]` | `json-object` | 采集多传感器一次性快照，按所请求传感器建键（`wifi`、`ble`、`lan`、`mdns`） |
| `diting stream [--sensors …] [--duration D] [--out FILE] [--notify]` | `json-lines` | 持续输出规范事件流 JSONL（默认 `wifi,latency,rf`；`--sensors all` 纳入 `ble,lan,mdns`） |
| `diting calibrate [--duration SECS]` | `text` | 采集空房间 RSSI 方差基线（写入 `./diting-baseline.json`） |
| `diting analyze [PATH ...] [--since D] [--for-llm] [--anonymize] [--raw] [--json]` | `json-object` | 将 JSONL 日志后处理为规则故障诊断及跨天时序/设备人口洞察 |
| `diting replay [PATH ...] [--type TYPES] [--limit N] [--no-delay] [--json]` | `json-lines` | 按时间顺序回放历史 JSONL 事件流，支持按事件类型过滤 |
| `diting troubleshoot <zoom\|slow\|roam> [--log PATH] [--json]` | `json-object` | 场景化链路故障诊断（输出 `{scenario, source, verdict, checks, recommendations}`） |
| `diting checkup [--no-ports] [--no-wifi] [--no-ble] [--no-gateway] [--duration D] [--json]` | `json-object` | 执行显式房间防偷拍、陌生蓝牙追踪器与路由器 UPnP/NAT-PMP/DNS 安全审计 |
| `diting outages [--days N] [--raw] [--json]` | `json-object` | 查询最近 N 天 Wi-Fi / 网关 / 外网断网区间账本与整体可用率百分比 |
| `diting history [--since D] [--category …] [--search Q] [--markdown] [--json]` | `json-object` | 查询统一历史断网与网络波动、设备上下线、安全告警时间线 |
| `diting devices [list\|trust\|flag\|reset\|trust-active] [ID] [--unconfirmed] [--json]` | `json-object` | 核查当前在线与最近 7 天设备，支持确认已知、标记可疑、重置与一键确认当前在线基线 |
| `diting report [--days N] [--markdown] [--json]` | `json-object` | 计算 7 天网络稳定性评分（`0–100`）、运营商/路由器/Wi-Fi 故障归因、高发抖动时段与新设备驻留摘要 |
| `diting companion <pair\|status\|unpair\|camera> [--relay URL] [--json]` | `json-object` | 查询或管理 `diting-mobile` 端到端加密配对状态、中继队列与远程摄像头开关 |
| `diting daemon <status\|start\|stop\|restart\|install\|uninstall\|logs\|run> [--json]` | `json-object` | 管理或查询用户级 `launchd` 7x24 后台哨兵服务（`dev.ccy.diting.daemon`） |
| `diting capture <start\|list\|status\|stop\|tail> [--name NAME] [--sensors …] [--json]` | `json-object` / `json-lines` | 管理 `~/.diting`（`DITING_STATE_DIR`）下的后台命名长时抓取会话 |
| `diting setup [--json]` | `json-object` | 非阻塞探测（`--json`）或交互式引导授予 macOS 定位、蓝牙与通知权限 |
| `diting update [--check] [--json]` | `json-object` | `--json` 下无副作用返回 `{current, latest, update_available}`，或原地执行版本升级（自动识别 Homebrew） |
| `diting capabilities [--json]` | `json-object` | 输出 CLI 自描述机器清单 |

`--duration`（用于 `scan`、`stream`、`checkup`、`capture`、`daemon run`）与 `--since`（用于 `analyze`）共用同一套时长语法：纯整数秒（`30`）或带 `s` / `m` / `h` / `d` 后缀（`45s`、`5m`、`2h`、`7d`）。

## 可依赖的硬性契约

- **`stdout` 纯净无杂音。** `--json` 模式及 `stream` 下，`stdout` 仅承载 JSON。场景识别提示、进度说明与弃用警告全部走 `stderr`，可直接管道进 `jq`。
- **报错结构化且零 traceback。** `--json` 执行失败时向 `stderr` 输出 `{"error": "<消息>", "code": <int>}` 并以对应码退出；除非设置 `DITING_DEBUG=1`，绝不打印 Python traceback。
- **退出码恒定。** `0` 成功 · `1` 运行时/传感器不可用/未关联 Wi-Fi · `2` 参数或用法错误。
- **JSON 键名恒为英文。** 无论是否传入 `--lang zh` 或 `DITING_LANG=zh`，所有 JSON 键名与协议枚举值始终保持稳定英文，仅人类可读提示做本地化。

## 常用自动化模式

先探测命令面、系统权限就绪态与当前连接质量：

```bash
diting capabilities --json | jq -r '.commands[].name'
diting setup --json        # {"location":true,"bluetooth":true,"notifications":true,"ready":true}
diting status --json | jq '{ssid: .connection.ssid, bssid: .connection.bssid, rssi: .connection.rssi_dbm}'
```

排查用户反馈的网络卡顿（会议冻结 / 网页慢 / 黏在远端 AP）：

```bash
diting troubleshoot zoom --json | jq '{verdict, checks, recommendations}'
diting outages --days 7 --json | jq '{uptime_pct, count, outages: .outages[:5]}'
diting report --days 7 --json | jq '{score, grade, attribution, peak_issue_window}'
```

执行房间隐私与路由器网关安全审计：

```bash
diting checkup --json | jq '{
  verdict,
  cameras: (.lan_findings | length),
  trackers: (.ble_findings | length),
  upnp_mappings: (.gateway_audit.upnp_mappings | length),
  dns_hijacked: .gateway_audit.dns_hijack_detected
}'
```

拉起后台全传感器长时观测并在稍后回收分析：

```bash
diting capture start --name nightwatch --sensors all --json
diting capture status --name nightwatch --json
diting capture stop --name nightwatch --json
diting analyze "$(diting capture status --name nightwatch --json | jq -r .capture_path)" --json | jq '.insights'
```

检查 7x24 后台守护进程与手机加密通道状态：

```bash
diting daemon status --json
diting companion status --json
```

## 权限前置检查（`diting.app`）

macOS 要求持有 `.app` 包身份（`diting.app`）并获授「定位服务」与「蓝牙」权限后，才会返回未遮蔽的 SSID/BSSID 与 BLE 广播。在判断 SSID 为空是否代表隐藏网络前，请先调用 `diting setup --json`：

- `"ready": true` —— 定位与蓝牙权限均已就绪；
- `"ready": false` —— 提示用户在桌面执行 `diting setup`（或在 `diting.app` 弹窗点允许）；macOS TCC 机制不允许后台进程静默自授权限。官方公证的 Developer ID 版本在后续 `diting update` 或 `brew upgrade` 升级中会自动继承该授权。

## 历史兼容动词

`once`（`→ status`）、`watch`（`→ stream`）与 `monitor`（`→ stream`）仍保留兼容转发（向 `stderr` 输出一行弃用提示），新脚本与 Agent 请统一使用 `capabilities --json` 中的规范动词名。
