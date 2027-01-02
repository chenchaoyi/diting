<sub>[English](../../tests/TESTING.md) · **中文**</sub>

# 测试设计

本文档是 diting 的 **canonical 测试计划**，与测试代码一起放在
`tests/` 目录。它描述测什么、为什么测，以及作为自动化用例的具体场景。
该目录的测试**必须与本文档保持一致** —— 调整 / 新增场景请先改这份
文档，再翻译成 Python 代码。

评审 PR 时请先读它；代码应当与文档一一对应。

---

## 1. 范围与六端面覆盖

`diting` 由六个协同产品端面（`CLI`、`TUI`、`Daemon`、`Menu Bar`、`Relay` 以及跨仓 `Mobile` 协议一致性）组成，横跨 Python、Swift（`helper/`）与 Cloudflare Worker JavaScript（`relay/`）三套技术栈。

### 自动化覆盖范围（纳入 `make check` 与 CI）

- **纯逻辑变换与领域模型（`L1`）**：物理 AP 聚簇、BLE 广播协议解码与抗轮换稳定身份、局域网设备分类、7 天稳定性评分与故障归因、房间隐私与网关体检评分、Swift 状态快照/配对 URI/体检 JSON 解析器，以及端到端加密原语。
- **组件与端面契约（`L2`）**：CLI `--json` 纯净 `stdout`/`stderr` 与退出码契约、Textual 面板与弹窗组件、**SwiftUI 菜单栏在真实 AppKit `NSHostingView` 下的双语排版零截断（`NSTextField` 固有宽度校验）与像素级渲染可观测性断言（`cd helper && swift test`）**，以及 `companion-protocol` v4 JSON Schema 与黄金测试向量一致性。
- **运行时与跨组件集成（`L3`）**：无头 `CaptureEngine` + `diting daemon` 生命周期、非阻塞 WebSocket/HTTP 协同桥与 `CameraSessionDriver`、Swift `DirectoryFileWatcher`（`kqueue` 目录监听）+ 模拟 CLI 控制器集成，以及 Cloudflare `workerd` + Durable Object（`ChannelHub`）+ D1 盲中继运行时测试（`cd relay && npm test`）。
- **应用级操作旅程（`L4`）**：16 个中英文合成 TUI 全屏交互与视觉断言场景（`scripts/tui_snapshot.py --mode regression --check`，共 48 项断言），以及安装器与 `.command` 脚本在 POSIX `/bin/sh` 下的真实执行旅程。
- **横向质量与架构门禁（`G`）**：`ruff`、`./scripts/check-design.sh`（工作流守卫、锁定 OpenSpec 2.2.0、中英文文档镜像对称、协议 SHA-256 清单，以及 **`scripts/check_test_architecture.py` 分层测试目录完整性门禁**）与 Hardened Runtime / 公证校验。

### 显式物理与系统边界（`M` —— 人工 / 真机验收边界）

- **真实射频场与 macOS 系统 TCC 弹窗**：无状态 CI 在硬件边界注入确定性桩或 `LiveRadioSnapshot`；真实 macOS 首次隐私授权弹窗、实体 iPhone OTA 远程相机与 APNs NSE 推送解密、以及物理 Intel Mac 真机均在每次发版的结构化测试报告（`docs/zh/RELEASE.md`）中如实记录执行证据或未覆盖边界。

---

## 2. 验证分层体系（对标 `gtmux` 边界分层模型）

测试分层按**所验证的系统边界**划分，而非按编程语言划分——Python、Swift 与 JavaScript 各自均可覆盖多个验证层级：

| 层级 | 要回答的问题与可观察判据 | `diting` 对应测试套件与入口 | 环境假设与诚实边界 |
|---|---|---|---|
| **L1 · 单元 / 纯逻辑** | 独立解析器、分类器、评分器与状态机在正常、边界与异常输入下是否产出精确结果？ | `tests/test_*.py`（纯逻辑、解码器、周报、体检、加密）、`helper/Tests/DitingMenuBarTests/MenuBarModelAndSnapshotTests.swift`、`helper/Tests/DitingMenuBarTests/HelperCoreTests.swift` | 合成时钟与输入；不直接证明 AppKit 实际排版或子进程接线 |
| **L2 · 组件 / 契约** | 单个 UI 组件、CLI 动词或协议边界是否正确消费状态、完整绘制无截断并输出合规结构？ | `tests/test_cli*.py`、`tests/test_tui_*.py`、`helper/Tests/DitingMenuBarTests/MenuBarLayoutAndTruncationTests.swift`（`NSHostingView` 中英零截断与像素差分）、`make sync-mobile-check` | 离屏 `NSHostingView` / 合成后端；不代表 `launchd` 常驻或真实无线网卡 |
| **L3 · 运行时集成** | 多个模块在真实异步事件循环、`kqueue`、多线程、管道与 Worker 运行时中能否无死锁配合？ | `tests/test_menubar_camera_and_daemon_sync.py`、`tests/test_stage3_daemon_and_menubar.py`、`helper/Tests/DitingMenuBarTests/MenuBarControllerIntegrationTests.swift`、`cd relay && npm test`（`workerd` + DO + D1） | 隔离临时目录 / 桩 CLI 或本地 `workerd`；不等同于公网生产边缘节点 |
| **L4 · 应用操作旅程** | 用户能否在渲染后的完整界面与打包产物上走通多步交互流程？ | `scripts/tui_snapshot.py --mode regression --check`（16 个中英场景、48 项断言）、安装器与 `.command` `/bin/sh` 执行验证 | 合成输入驱动；真机射频巡检使用 `--mode explore` |
| **G · 质量与架构门禁** | 源码、OpenSpec、双语文档、协议哈希与三端测试目录是否满足全局结构不变量？ | `make lint`、`./scripts/check-design.sh`、`python3 scripts/check_test_architecture.py`（`make test-design`） | 拦截漂移与漏登记测试；结构门禁是对行为断言的补充而非替代 |
| **M · 人工 / 真机边界** | 系统原生 TCC 授权、Gatekeeper 公证验签、真实射频环境与手机实机联动是否可用？ | 安装后实机冒烟（`spctl`、`stapler`、`diting status/scan/checkup/daemon`、iPhone 扫码与远程相机实测） | 按 `docs/zh/RELEASE.md` 记录精确命令、结果与时间戳 |

### 六端面 × 验证层级覆盖矩阵

| 产品端面 | L1（纯逻辑） | L2（组件 / 契约） | L3（运行时集成） | L4 / G / M |
|---|---|---|---|---|
| **CLI** | 参数/时长解析、退出码映射 | `test_cli*.py`（`--json` 纯净流与中英报错契约） | 子进程与 `capture` 会话生命周期 | `capabilities --json` 自描述门禁 |
| **TUI** | 漫游评分、CJK 单元格列宽计算 | Textual 面板与弹窗测试（`test_tui_*.py`） | 轮询器 + Companion + `daemon.lock` 共存 | `tui_snapshot.py --mode regression --check`（16 场景） |
| **Daemon** | 文件锁/PID/周报/断网账本模型 | `daemon-status.json` 与 `launchd` plist 契约 | `run_daemon_async`、非阻塞 WS 热重载、毫秒级响应式状态落盘 | 实机 `launchctl` 与公证二进制冒烟 |
| **Menu Bar (`diting.app`)** | `MenuBarModelAndSnapshotTests.swift`、`HelperCoreTests.swift`（`MenuSnapshot`、实时网卡兜底、`CheckupReportSnapshot`、配对 URI、Retina 图标、802.11 IE 解码、单实例锁与相机缩图） | `MenuBarLayoutAndTruncationTests.swift`（`NSHostingView` 中英 10 状态零截断与像素差分验证） | `MenuBarControllerIntegrationTests.swift`（`kqueue` 目录监听 + 模拟 CLI 内联隐私体检/配对/相机/守护控制） | `codesign --strict`、`stapler validate`、`spctl` |
| **Relay (`relay/`)** | Bearer HMAC 与字段校验 | HTTP 状态码 / 信封 / `410` 墓碑契约 | `relay/test/relay.test.js`（54 条 `workerd` + DO WebSocket + D1 + APNs 用例） | 线上 `/healthz` 探针 |
| **Mobile 协议层** | 权威 JSON Schema 与加密原语 | `test_companion_protocol.py` + `scripts/sync_protocol.py --check` | 桌面 ↔ 手机 v4 指令/回执/媒体流闭环 | `diting-mobile` Flutter 测试套件（`585+` 用例） |

---

## 2.5. Spec 覆盖矩阵

`openspec/specs/<name>/spec.md` 里每条 Requirement，本表都指出对应的
测试。标 **(review-enforced)** 表示是约定，违反需要 reviewer 拦，没
办法做单元测试；标 **(regression-only)** 表示通过
`scripts/tui_snapshot.py --mode regression` 而不是 pytest 直接验证。
**(gap)** 标的是当前没有自动化覆盖，需要在路线图里补。

任何 spec 加新 Requirement 时，本表必须同步加一行（并补对应测试，
除非 review-enforced）。

### `analyze`

| Requirement | 测试 |
|---|---|
| 纯规则、不联网 | (review-enforced — 代码不 import 任何网络库) |
| 报告以 span / 计数 / 关联时间线开头 | `test_analyze.py::test_render_includes_path_and_event_counts`、`::test_analyze_records_associations_and_roams` |
| Insights 由命名启发式产出，触发条件显式 | `test_analyze.py::test_repeated_disassociates_warns`、`::test_loss_burst_present_warns_real_loss`、`::test_short_session_triggers_low_data_hint`、`::test_timezone_mismatch_heuristic_triggers_on_hour_jump`、`::test_single_ap_medium_only_triggers_redundancy_hint`、`::test_latency_without_loss_triggers_jitter_hint` |
| 丢包率自动识别 0..1 分数 vs 0..100 百分比 | `test_analyze.py::test_loss_burst_present_warns_real_loss`（覆盖 scaled-loss 路径） |
| 时长格式诚实（`30s`，永远不写 `1 min`） | `test_tui_helpers.py::test_format_duration_short_buckets`、`::test_format_duration_short_negative_clamps_to_zero` |
| 有 insight 时才出 TODO 段 | `test_analyze.py::test_render_handles_zero_events`、`::test_empty_log_warns` |
| 多文件 glob 输入 — 多个 JSONL 合并为单个按时间戳排序的事件流 | `test_analyze.py::test_glob_expansion_via_multiple_paths_aggregates_into_single_report` |
| `--since DURATION` 解析 `<int><unit>` 形式并过滤最近 DURATION 内的事件 | `test_analyze.py::test_since_filter_parses_30d_24h_15m_etc`、`::test_since_filter_rejects_invalid_format`、`::test_filter_since_drops_events_outside_window` |
| `Scope` 头行：文件数 + 观察跨度 + 当前 `--since` | `test_analyze.py::test_scope_header_renders_single_file_no_since`、`::test_scope_header_renders_multi_file_with_since` |
| `aggregate_hour_of_day` — 24 桶 + 每桶事件类型 Counter | `test_analyze.py::test_aggregate_hour_of_day_buckets_events_into_24_slots`、`::test_aggregate_hour_of_day_carries_type_breakdown` |
| `aggregate_day_of_week_x_hour` — 7×24 整数网格；渲染用 `▁▂▃▄▅▆▇█` 密度块 | `test_analyze.py::test_aggregate_day_of_week_x_hour_returns_7x24_grid`、`::test_render_day_x_hour_heatmap_normalises_to_block_chars` |
| `aggregate_per_network` — 通过 connection_update 历史走查归到关联 BSSID；找不到归 `(unknown network)` | `test_analyze.py::test_aggregate_per_network_groups_by_associated_bssid`、`::test_aggregate_per_network_attributes_orphan_events_to_unknown` |
| `aggregate_daily_trend` — 每日总数 + 7 天滚动均值；按事件家族出 sparkline | `test_analyze.py::test_aggregate_daily_trend_yields_per_day_counts`、`::test_aggregate_daily_trend_includes_rolling_avg`、`::test_render_daily_trend_emits_one_sparkline_per_family` |
| `aggregate_top_contributors` — 三套子排行（BSSID / BLE / LAN）按各自信号计数 | `test_analyze.py::test_top_contributors_ranks_bssids_by_roam_plus_stir`、`::test_top_contributors_ranks_ble_by_stable_identity_not_rotating_id`、`::test_top_contributors_ranks_lan_hosts_by_dhcp_rotation_count` |
| **fix-analyze-cross-blocks** —— 跨会话渲染块遵循 `--lang zh`；top-contributors BLE 按稳定身份排名（轮换 id 折叠） | `test_analyze.py::test_cross_session_blocks_localized_under_zh`、`::test_top_contributors_ranks_ble_by_stable_identity_not_rotating_id` |
| 跨会话块「只追加」— 单文件无 `--since` 时旧布局原样保留 | `test_analyze.py::test_single_file_no_since_preserves_existing_layout`、`::test_multi_file_or_since_appends_cross_session_blocks` |
| **enrich-temporal-analysis** —— 时序分析在长跨度（≥ `_LONG_SPAN`）也启用，不再只看多文件 / `--since`；短的单文件保持精简 | `test_analyze.py::test_long_span_enables_temporal_aggregations`、`::test_short_span_stays_lean` |
| **enrich-temporal-analysis** —— `_ble_stable_key` 复用 `familiarity_key`（按物理设备计数，绝不用滚动 `identifier`）；`aggregate_ble_population` 把常驻（跨越大部分时间窗）与单小时过客分开，并统计不可定位的 sighting | `test_analyze.py::test_ble_stable_key_matches_familiarity_key`、`::test_population_counts_distinct_devices_not_rotating_ids`、`::test_population_splits_residents_from_passersby` |
| **enrich-temporal-analysis** —— `aggregate_ble_dwell` 从 left 的 `seen_for_seconds` 算 p50/p90 + 短暂(<2min)/逗留/常驻(≥30min) 三分；`aggregate_hourly_rhythm` 按类别找峰/谷小时 + top-3 小时集中度；`aggregate_co_peaks` 找 ≥2 类别共峰的小时 | `test_analyze.py::test_dwell_summary_splits_transient_lingering_resident`、`::test_hourly_rhythm_finds_peak_quiet_and_concentration`、`::test_co_peaks_detects_shared_peak_hour` |
| **enrich-temporal-analysis** —— 启发式：到达节律点名峰/谷；停留读出人流；人口报告固定装置 vs 过客；off-hours 按场景门控（公司夜间）；共峰是假设 + 后续窗口，绝不断言因果 | `test_analyze.py::test_arrival_rhythm_insight_names_peak_and_quiet`、`::test_dwell_insight_reads_transient_foot_traffic`、`::test_population_insight_reports_fixtures_vs_passersby`、`::test_off_hours_insight_scene_gated_office`、`::test_co_peak_insight_is_hypothesis_with_follow_up` |
| **enrich-temporal-analysis** —— `--for-llm` prompt 带上时序与人口的分析视角（节律、按稳定身份的复现并提醒 MAC 轮换会高估、停留、共现、off-hours、「说出它意味着什么」）；长日志的场景段写出观测到的峰/谷 | `test_analyze.py::test_llm_prompt_includes_temporal_lenses`、`::test_llm_prompt_warns_rotating_mac_overcount`、`::test_scene_paragraph_states_rhythm_on_long_log` |
| **enrich-temporal-analysis（基准资产）** —— `tests/fixtures/analyze-baseline.jsonl` 是脱敏后的真实 13 小时公司日志（`scripts/scrub_capture.py`）；analyze 在其上复现一致（4442 事件、79 台稳定键设备、停留 p50 9.4s、节律峰值 20:00、共现洞察）。把 analyze 钉在真实世界基准上，并守护该资产不含 PII | `test_analyze_baseline.py::test_baseline_population_by_stable_identity`、`::test_baseline_dwell_is_high_transient`、`::test_baseline_arrival_rhythm`、`::test_baseline_insights_present`、`::test_fixture_carries_no_obvious_pii` |
| **simplify-llm-bundle** —— `--for-llm` 写**一个**合并的 `.md`（分析提示词 + 报告内联，用 `---` 分隔），不再是 `report.md`/`prompt.txt` 两个文件；默认 `./diting-analysis-for-llm-<ts>.md`（相对当前目录）；默认把合并文档复制到剪贴板；`-o` 可给 `.md` 文件或目录；`-o` 指向已存在的非 `.md` 文件 → 用法错误（exit 2） | `test_analyze.py::test_for_llm_writes_single_combined_file`、`::test_for_llm_copies_combined_doc_to_clipboard_by_default`、`::test_for_llm_default_file_is_cwd_relative_not_repo`、`test_cli.py::test_for_llm_is_boolean_does_not_eat_input`、`::test_for_llm_out_path_is_a_non_md_file_is_usage_error` |
| 报告 Markdown 含 Glossary；ASCII 图在 ` ```text ` 围栏块里；排行数据为 Markdown 表 | `test_analyze.py::test_render_markdown_includes_glossary`、`::test_render_markdown_wraps_ascii_in_fenced_blocks`、`::test_render_markdown_renders_per_network_as_table` |
| Prompt 模板含 role + 任务 + 输出格式 + 「不要超出数据推断」护栏 + 匿名感知条款 | `test_analyze.py::test_build_llm_prompt_includes_all_five_sections`、`::test_build_llm_prompt_substitutes_span_and_files` |
| `--anonymize` 用首见顺序的稳定句柄替换 SSID / BSSID / RFC1918 IP / 主机名 / BLE 标识 / MAC | `test_analyze.py::test_anonymizer_assigns_stable_handles`、`::test_anonymizer_same_value_returns_same_handle`、`::test_render_markdown_with_anonymize_replaces_identifiers` |
| 公网 IP（8.8.8.8、1.1.1.1）原样保留；厂商 + 类别名不变 | `test_analyze.py::test_anonymizer_preserves_public_ip_addresses`、`::test_anonymizer_passes_through_vendor_names` |
| 匿名映射只打到终端；合并文件里是占位说明，不含映射，且映射绝不复制到剪贴板 | `test_analyze.py::test_render_markdown_anonymization_section_is_placeholder` |
| **simplify-llm-bundle** —— 终端引导是 provider-neutral（「任意 AI 聊天」），确认已复制到剪贴板，示例里点名 DeepSeek/Gemini/Kimi，未开 `--anonymize` 时仍保留提示 | `test_cli.py::test_for_llm_guidance_is_provider_neutral_and_names_deepseek` |
| **localize-llm-document** —— `--lang zh` 下 `--for-llm` 文档（分析师提示词 + 报告 Markdown + 术语表 + 场景背景）渲染为中文，且提示词要求模型用中文回答；技术 token（`ble_device_seen`、BSSID）保持原样；英文不变 | `test_analyze.py::test_llm_document_follows_lang_zh` |
| **analyze-observability** —— analyze 从抓取字段合成 3 个段落：**监听覆盖 / 负空间**（活跃监听 + 0 事件 → 「监听了但安静」判定，如「latency 已探测、0 spike → 稳定」；未活跃 → 「未监听」）、**连接质量**（来自 link_state+link_sample 的 RSSI p50/min/max + SNR + 信道/频段/PHY）、**邻居**（来自 scan_summary 的 邻居 + 同信道）；渲染进终端 + LLM 文档（EN+ZH）+ `--json`；提示词让模型读覆盖段；旧日志上自动省略 | `test_analyze.py::test_coverage_negative_space_monitored_quiet_vs_not_observed`、`::test_connection_quality_rssi_distribution`、`::test_neighbors_section`、`::test_observability_omitted_for_pre_observability_log`、`::test_observability_in_json_and_zh` |
| **for-llm-raw** —— `--for-llm --raw` 引用已有输入日志（不重写），引导列出它供附加；`--raw` 隐含 `--for-llm`；提示词提到随附的原始日志；`--raw --anonymize` 写一个脱敏的 `diting-raw-anonymized-<ts>.jsonl`（SSID/BSSID/RFC1918 IP/主机名/BLE id/MAC/**name** → 稳定句柄，公网 IP + 厂商原样）并引用它而非原文件 | `test_cli.py::test_for_llm_raw_references_original_no_rewrite`、`::test_raw_implies_for_llm`、`::test_raw_anonymize_writes_scrubbed_log_with_matching_handles`、`::test_scrub_event_maps_identifiers_keeps_public_ip` |
| **harden-security-privacy-and-state-dir** —— `--anonymize` 脱敏 `addresses` + `addrs`、`location`（`LOC_N`）、`nbns_name`/`upnp_friendly_name`、嵌套 `insight.detail` 字典与正文、CGNAT（`100.64/10`）、link-local（`169.254/16`）与可识别 IPv6（公网 DNS 原样保留）；在 `--for-llm`、`--json`（映射输出到 stderr）与普通终端渲染均生效；`scripts/scrub_capture.py` 复用 `diting.analyze` 单一字段表 | `test_analyze.py::test_anonymizer_redacts_cgnat_link_local_and_ipv6`、`::test_scrub_event_redacts_addresses_location_and_insight_detail`、`::test_render_markdown_redacts_insight_detail_ips_and_locations`、`::test_render_and_report_to_dict_support_anonymizer`、`test_cli.py::test_analyze_plain_and_json_honor_anonymize`、`test_analyze.py::test_scrub_capture_script_shares_canonical_fields` |
| **improve-observation-accuracy-and-nonblocking-io** —— 多文件 `analyze` 按解析后的 epoch 排序；`aggregate_per_network` 跟踪 `roam` 并用 `bisect_right`；`aggregate_ble_population` 按 `(date, hour)` 分桶；T4 off-hours 排除 `session_meta`/`link_sample`/`scan_summary` 心跳；`EnvironmentMonitor` 适配 ~7s 邻居扫描窗并计算真实波动时长；`ThreatEngine` 检测 `roam` 安全降级并防同 AP VPN 抖动误报；`InsightEngine` 过滤 `at_launch`；`LANInventoryPoller` 跨 sweep 保留 NBNS/UPnP 且 `lan_classify` 仅对 Xbox 判 `gaming`；`latency.py` 优先 IPv4 DNS 且显式 IPv6 走 `ping6`；`macos_backend` 保留 `6 GHz` 并复用 `SCDynamicStore` 读 IPv4/网关；`apple_continuity.py` 统一高低 nibble；`main.swift` 补 `open -n`、固定 ARC 根引用、`sampleSecurity` 强优先、Eddystone-EID `0x30` | `test_analyze.py::test_sort_events_by_epoch_handles_mixed_offsets`、`::test_aggregate_per_network_tracks_roam_transitions`、`::test_population_buckets_multi_day_hours_separately`、`::test_off_hours_excludes_heartbeat_sampling_events`、`test_environment.py::test_neighbor_7s_scan_cadence_computes_sigma_and_detects_stir`、`::test_duration_above_threshold_tracks_excursion_not_total_history`、`test_threats.py::test_roam_security_downgrade_detected`、`::test_same_ap_vpn_network_change_does_not_fire_follows_you`、`test_insights.py::test_at_launch_arrivals_do_not_fire_new_device_cluster`、`test_lan.py::test_merge_arp_preserves_nbns_and_upnp_across_sweeps`、`test_device_class.py::test_microsoft_surface_not_gaming_and_xbox_is_gaming`、`test_latency.py::test_resolve_dns_anchor_prefers_ipv4_over_ipv6`、`test_macos_backend.py::test_get_connection_preserves_6ghz_band`、`test_decoders.py::test_nearby_info_canonical_short_form` |
| `session_meta` 消费：Markdown 报告头显示 scene + scene_source；多会话混合时聚合；缺失 session_meta 时降级为 `unknown`；同场景多源时优先级 cli > env > default | `test_analyze.py::test_analyze_collects_scene_from_session_meta`、`::test_analyze_multi_scene_mix_recorded_in_order_seen`、`::test_analyze_missing_session_meta_leaves_scenes_empty`、`::test_scene_summary_single_scene_names_source`、`::test_scene_summary_source_promotion_uses_strongest`、`::test_render_markdown_includes_scene_line`、`::test_render_markdown_pre_scene_aware_shows_unknown` |
| **capture-context** —— `session_meta` 带一个 `monitors` 覆盖清单（wifi/ble/lan/latency/rf_stir 的 `active` + 节奏/目标）+ `permissions.location`，让「没有事件」读作「监听了但安静」；`associated` 的 `link_state` 带一个嵌套的 local-only `quality` 对象（RSSI/噪声/SNR/速率/信道/带宽/频段/PHY），在 companion 上线前被剥离（不与 `ble_device_seen.rssi_dbm` 冲突） | `test_event_log.py::test_session_meta_carries_monitors_manifest_and_permissions`、`::test_associated_link_state_carries_nested_quality_with_snr`、`::test_link_state_quality_is_local_only_stripped_before_wire` |
| **capture-sampling** —— 关联期间写入限流（≥60 s）的 `link_sample` 事件（随时间的嵌套 `quality`）和每次扫描的 `scan_summary`（`neighbor_count` + 相对当前信道的 `co_channel_count`）；两者都是 local-only（仅 sink 的 `_emit_local`，绝不交给 companion observer） | `test_event_log.py::test_link_sample_throttles_to_one_per_window_and_nests_quality`、`::test_scan_summary_counts_neighbors_and_co_channel`、`::test_link_sample_and_scan_summary_are_local_only` |
| `--for-llm` 把 `[Scene context]` 段落注入 prompt 开头；回填观察到的 BSSID + BLE 数量；多场景 bundle 要求 LLM 跨场景对比；不带 session_meta 的日志退回到通用 prior | `test_analyze.py::test_build_llm_prompt_starts_with_scene_context`、`::test_build_llm_prompt_includes_observed_counts_when_available`、`::test_build_llm_prompt_multi_scene_acknowledges_mix`、`::test_build_llm_prompt_pre_scene_aware_falls_back_to_general_priors` |
| **analysis-single-pass-package** —— `diting.analysis` 模块化包（`models`/`parsing`/`aggregators`/`heuristics`/`anonymize`/`render`/`llm`）+ `diting.analyze` 兼容转发层；`analyze()` 在单遍扫描中对每条事件最多解析一次时间戳（`<= len(events)`），覆盖核心统计、可观测性、跨会话聚合与启发式规则，且基线报告输出逐字节一致 | `test_analyze.py::test_analyze_parses_each_timestamp_at_most_once`、`test_analyze_baseline.py` |
| **round5-desktop-decoders-cli-analysis-relay** —— BLE 厂商别名统一诊断分桶并覆盖长 SIG 名（`Bluetrum`、`Samsung` 等），`ble.py` 识别 Find My `FD44`，CLI 保持 `KeyboardInterrupt` 退出码 `130` 并校验非正 `--duration`，`analysis/aggregators.py` 防护 `NaN`/`Inf`/不可哈希字段，`--anonymize` 脱敏 `source_paths`/`service_data_id`/`manufacturer_hex`，`CaptureEngine.run` 在 `_setup` 异常时安全清理，`diting-baseline.json` 原子 `0600` 写入且支持 `0.0` 标准差，`familiarity.py`/`network.py` 防护脏数据，`relay/` 对已撤销通道 `GET` 返回 `403`、清理过期 `apns_token`、校验 WS `ch` 并在 `403` 时失效 APNs JWT | `test_round5_decoders_cli_analysis_relay.py`、`relay/test/relay.test.js` |
| **round6-desktop-helper-companion-e2e** —— Swift helper 外层启动器根据 JSON 载荷透传真实非零退出码（修复 LaunchServices `open -W` 恒返 0），`_helper.py` 优先校验 JSON `code`/`error` 且 `camsnap` 超时终止进程组，`enable_camera()` 放宽至 38s 匹配 30s 系统权限窗，`CamStream`/`CameraSessionDriver` 在错误 JSON 与提前 EOF 时可靠清理，`CompanionSink`/`RelayClient`/`DitingApp` 在解绑或 HTTP 403 撤销后停止轮询并解绑状态，`camera_checkup._collect_wifi_aps` 透传 `scan_with_error` 错误 | `test_round6_helper_companion_e2e.py` |
| **round7-desktop-convergence-and-regressions** —— 抽取真实的 `DitingApp._apply_companion_sink` 防止撤销/解绑触发 `AttributeError`，对齐 `WiFiAssociate.swift` 外层退出码与 `_ASSOCIATE_EXIT_TO_CODE`（`5/6/7/8`），修复 `LANInventoryPoller` 调用 `probe_ssdp(listen_s=...)` 关键字参数错误，校验 `gateway_audit.is_lan_http_url()` 端口合法性，加固 `install.sh`/`package_release.sh` 在 `set -euo pipefail` 下的健壮性并同步 README/CLI 清单 | `test_round7_convergence_regressions.py` |
| **round8-desktop-sessions-companion-events** —— 拦截 `SessionStore` 读/删/写路径穿越（`..` 与绝对路径），在 `CompanionScreen._content()` 持久化前校验 `qr_uri()`，为 `diting companion camera` 补齐 `--json` 输出，在 `EventLogger.to_path()`/`_resolve_log_path()` 展开 `~`，并在 `events.event_to_jsonl()` 补全 `NetworkChangeEvent`/`InsightEvent`/`LANActiveProbeConsentedEvent` 序列化 | `test_round8_sessions_companion_events.py` |

### `anomaly-watchdog`

| Requirement | 测试 |
|---|---|
| `--notify` 对 `rf_stir` / `latency_spike` / `loss_burst` 三种异常都触发 macOS 通知中心横幅（`monitor` 与默认 TUI 子命令均生效） | `test_watchdog.py::test_maybe_notify_fires_for_latency_spike`、`::test_maybe_notify_fires_for_loss_burst`、`::test_maybe_notify_fires_for_rf_stir_high_confidence`、`::test_maybe_notify_silent_when_notify_disabled`（调用方早返）；TUI wire-up：`test_tui_smoke.py::test_app_with_notify_calls_watchdog_on_event` |
| `rf_stir` 通知按 `DITING_NOTIFY_STIR_CONFIDENCE` 阈值（默认 `high`，可选 `medium` / `all`）过滤 | `test_watchdog.py::test_should_notify_stir_default_gate`、`::test_should_notify_stir_medium_gate`、`::test_should_notify_stir_all_gate`、`::test_watchdog_config_falls_back_on_invalid_stir_gate` |
| 按 (event-type, target) 维度的静默窗口（默认 60 s，`DITING_NOTIFY_SILENCE_S` 可覆盖） | `test_watchdog.py::test_silence_clock_first_fire_returns_true`、`::test_silence_clock_second_fire_within_window_returns_false`、`::test_silence_clock_second_fire_after_window_returns_true`、`::test_silence_clock_independent_per_tuple`、`::test_watchdog_config_defaults_when_env_unset`、`::test_watchdog_config_parses_valid_env`、`::test_watchdog_config_falls_back_on_invalid_silence` |
| 通知通过 helper bundle 的 `notify` 子命令派发（图标 = diting logo）；helper 不存在则静默跳过（不再 fallback 到 osascript） | `test_watchdog.py::test_macos_notify_invokes_helper_notify_subcommand`、`::test_macos_notify_silent_when_helper_absent` |
| **add-insight-events** / **add-threat-detections** —— `--notify` 为 `note`/`warn`/`critical` 的 `insight` 弹通知（正文 = 合成的一行摘要；`critical` = 威胁层）；`info` 不通知；静默窗口按 insight `code` 计键，使不同 insight 各自去抖 | `test_watchdog.py::test_maybe_notify_fires_for_warn_insight`、`::test_maybe_notify_fires_for_critical_threat`、`::test_maybe_notify_skips_info_insight`、`::test_insight_silence_window_keyed_per_code` |

### `ble-decoders`

| Requirement | 测试 |
|---|---|
| Decoder 是 `@register` 装饰过的函数 | `test_decoders.py::test_registry_has_built_in_decoders` |
| Decoder 永不在格式不对时抛 | `test_decoders.py::test_decode_all_swallows_decoder_exceptions`；每个协议另有 `test_*_skips_truncated_*`、`test_*_skips_when_too_short` |
| 输出键带协议命名空间前缀 | (review-enforced — 代码 review 时确认；canonical-decode 测试断言带前缀的键) |
| 内置 decoder 覆盖公开 spec 协议 | `test_decoders.py::test_ibeacon_canonical_decode`、`::test_eddystone_url_canonical_decode`、`::test_eddystone_uid_decode`、`::test_eddystone_tlm_decode`、`::test_eddystone_eid_frame_recognised_but_not_decoded`、`::test_nearby_info_canonical_short_form`、`::test_find_my_short_form_minimum_payload`、`::test_handoff_canonical_decode`、`::test_handoff_chained_with_nearby_info_decodes_both`、`::test_ms_device_beacon_real_capture`、`::test_swift_pair_decodes_utf8_model_name`、`::test_ruuvi_format5_canonical_decode`、`::test_xiaomi_canonical_decode_with_body`、`::test_xiaomi_short_frame_decodes_just_frame_byte`、`::test_xiaomi_skips_non_xiaomi_cid` |
| 不为含义未稳定的 bit 编造语义 | (review-enforced — 内置 decoder 都只暴露 byte hex) |
| Decoder 用识别字节做 gate | `test_decoders.py::test_ibeacon_skips_non_apple_cid`、`::test_nearby_info_skips_non_apple_cid`、`::test_eddystone_skips_non_feaa_service_data`、`::test_ms_device_beacon_skips_when_subtype_is_swift_pair`、`::test_ruuvi_skips_non_ruuvi_cid` |
| 通用 `manufacturer` 识别器为长尾厂商呈现 cid/厂商/body；跳过已有专用 decoder 的 cid；缺失/过短时弃权；不编造 device_type | `test_decoders.py::test_manufacturer_generic_surfaces_cid_and_body`、`::test_manufacturer_generic_surfaces_vendor_name_when_known`、`::test_manufacturer_generic_skips_dedicated_cids`、`::test_manufacturer_generic_abstains_without_or_on_short_mfg` |

### `ble-detail-modal`

| Requirement | 测试 |
|---|---|
| 行选择按 identifier、跨 snapshot 稳定 | `tui_snapshot.py::ble_detail_decoded`（regression-only） |
| 键盘 `up` / `down` / `enter` / `i` 优先级绑定 | `tui_snapshot.py::ble_detail_decoded` 用 `down` × N + `i` 走光标（regression-only） |
| 鼠标单击 → 选中并 inspect | (gap — 人工 / 后续回归) |
| Modal 渲染所有 BLEDevice 字段 + 解码后 payload | `tui_snapshot.py::ble_detail_decoded` 断言 `Decoded section header`、`iBeacon UUID rendered`、`iBeacon major+minor`（regression-only） |
| Activity 段对已连接外设隐藏 ad_count | (review-enforced；在 `live_ble_detail` 真机捕获里可见) |
| ≥ 2 历史样本时显示 RSSI sparkline | `test_tui_helpers.py::test_rssi_sparkline_empty_history_returns_empty`、`::test_rssi_sparkline_single_sample_returns_empty`、`::test_rssi_sparkline_constant_rssi_renders_flat_line`、`::test_rssi_sparkline_maps_extremes_to_top_and_bottom_blocks`、`::test_rssi_sparkline_renders_one_char_per_sample`（渲染）；`test_ble.py::test_history_records_and_returns_samples_in_order`（数据通路） |
| Esc / `i` / `q` 关闭 modal 不动选择 | (人工；模态 binding 是声明式的) |
| 距离估算标 "rough free-space" | `test_tui_helpers.py::test_free_space_distance_m_at_one_meter_returns_one`、`::test_free_space_distance_m_doubles_at_minus_six_db`、`::test_free_space_distance_m_zero_rssi_returns_none` |
| Services / Extra UUID lists 空状态以独立的 dim-italic 占位行渲染（不走 `_label`，避免拖一个 em-dash 尾巴） | `test_tui_helpers.py::test_ble_detail_services_empty_state_has_no_trailing_emdash`、`::test_ble_detail_extra_uuids_empty_state_has_no_trailing_emdash` |

### `bonjour-detail-modal`

| Requirement | 测试 |
|---|---|
| Bonjour 行按 service-instance FQDN 选中，re-sort + churn 不丢 | `test_tui_smoke.py::test_bonjour_selection_keyed_by_fqdn_survives_resort`、`::test_bonjour_selection_clears_when_target_drops_out` |
| 键盘 `up` / `down` / `enter` / `i` priority binding（Bonjour 视图外 no-op） | `test_tui_smoke.py::test_bonjour_inspect_opens_modal_on_first_press` |
| 鼠标点击 → 一手选中+打开 modal | （人工；鼠标路径与键盘 `i` 共用 `_bonjour_set_selected(inspect=True)` 入口） |
| Modal 渲染每个 `BonjourDevice` 字段，过长 TXT 值做折叠 | `test_tui_helpers.py::test_bonjour_detail_renders_identity_network_txt_activity_sections`、`::test_bonjour_detail_folds_long_txt_values`、`::test_bonjour_detail_omits_txt_section_when_empty` |
| 服务类别走 i18n 翻译 | `test_tui_helpers.py::test_bonjour_detail_renders_translated_category_when_known`、`::test_bonjour_detail_omits_category_row_when_unknown` |
| Identity 段在 `BonjourDevice.vendor_trace` 有值时为 vendor 行追加 ` · via <trace>` 注解 | `test_tui_helpers.py::test_bonjour_detail_vendor_trace_annotation_appears_when_set`、`::test_bonjour_detail_vendor_trace_omitted_when_none` |
| Other services on this host 段列出同 host（或匿名 host 时通过 addresses 重叠）的其他 `BonjourDevice`；只有自身一个服务时省略 | `test_tui_helpers.py::test_bonjour_detail_other_services_omitted_when_lone_host`、`::test_bonjour_detail_other_services_lists_same_host_categories`、`::test_bonjour_detail_other_services_falls_back_to_addresses` |
| TXT records 段先渲染 Decoded（注册到 `mdns_txt_decoders` 的已知键），再渲染 Raw；Decoded 命中的键不出现在 Raw 表里 | `test_tui_helpers.py::test_bonjour_detail_decoded_txt_appears_for_known_keys`、`::test_bonjour_detail_decoded_txt_skipped_when_no_known_keys`；decoder 单测见 `test_mdns_txt_decoders.py` |
| Cross-surface 段把 Bonjour host 关联到 Wi-Fi peer（规则 1：IP 命中 → "local Mac"）、关联到 BLE peripheral（规则 2：TXT deviceid MAC 在 `manufacturer_hex` 中作为字节出现）、以及通过 hostname 模式关联到附近的 Apple-Proximity BLE 设备（规则 3，"likely" 修饰）；三条规则都不匹配时整段省略 | `test_tui_helpers.py::test_bonjour_cross_surface_omitted_when_no_refs`、`::test_bonjour_cross_surface_local_mac_when_ip_matches`、`::test_bonjour_cross_surface_local_mac_omitted_when_ips_disagree`、`::test_bonjour_cross_surface_ble_via_deviceid_finds_mac_in_manufacturer_hex`、`::test_bonjour_cross_surface_ble_via_deviceid_omitted_when_no_match`、`::test_bonjour_cross_surface_ble_via_hostname_pattern_hedges_likely`、`::test_bonjour_cross_surface_ble_via_hostname_skipped_for_non_apple_host` |
| Esc / `i` / `q` 关闭 modal 不动选择 | （review-enforced；binding 是声明式的） |

### `bluetooth-scanning`

| Requirement | 测试 |
|---|---|
| 每行 helper JSONL → 一个 BLEDevice | `test_ble.py::test_parse_advertisement_populates_all_fields`、`::test_parse_subsequent_advertisement_carries_history`、`::test_line_without_id_field_skipped` |
| Vendor 解析：5 步确定性链 | `test_ble.py::test_vendor_fallback_via_member_uuid_when_manufacturer_id_absent`、`::test_manufacturer_id_takes_priority_over_member_uuid_vendor`、`::test_service_data_uuid_resolves_vendor_when_service_uuids_empty`、`::test_advertising_vendor_falls_back_to_name_pattern`、`::test_vendor_id_carries_forward_when_scan_response_omits_manufacturer_data` |
| 已连接外设走独立代码路径 | `test_ble.py::test_connected_line_routes_to_connected_dict_only`、`::test_connected_entries_skip_advertising_ttl`、`::test_connected_snapshot_sentinel_prunes_disappeared_entries` |
| 轮换标识合并 | `test_ble.py::test_merge_folds_same_vendor_and_name_within_rssi_window`、`::test_merge_keeps_distant_rssi_separate`、`::test_merge_sorts_by_rssi_descending` |
| `(anonymous)` 与 `(unknown)` 区分 | `test_ble.py::test_merge_does_not_combine_anonymous_devices`（数据通路）；`tui_snapshot.py::ble_normal`（渲染） |
| RSSI 平滑保稳定排序 | `test_ble.py::test_rssi_smooth_seeds_from_first_sample`、`::test_rssi_smooth_dampens_packet_jitter`、`::test_merge_sort_key_uses_smoothed_rssi` |
| Schema-4 raw 字段透传到 BLEDevice | `test_ble.py::test_schema_4_raw_passthrough_fields_populate`、`::test_schema_4_fields_default_when_helper_omits`、`::test_schema_4_fields_carry_forward_on_scan_response` |
| BLE history 限长 + 剪枝 | `test_ble.py::test_history_records_and_returns_samples_in_order`、`::test_history_drops_none_rssi`、`::test_history_caps_at_maxlen`、`::test_history_get_unknown_device_returns_empty`、`::test_history_expire_drops_devices_not_in_set` |
| Categories 诊断行排除协议工具类 GATT 服务 | `test_ble.py::test_service_category_category_only_excludes_protocol_services` |
| Vendors 诊断行标注 RPA 轮换折叠数 | `test_tui_helpers.py::test_ble_vendors_line_annotates_folded_rotation_count`、`::test_ble_vendors_line_skips_annotation_when_nothing_folded` |
| **fix-tui-render-ambiguities** —— BLE 诊断计数与列表对得上：可见设备行写作 `N advertising`（而非读起来像总数、却比页脚少了独立 Connected 计数的 `N total` —— 30 对页脚 32）；Vendors 折叠标注点明单位 `(+N rotations folded)`（统计被折叠的轮换标识广播，而非厂商）；长尾 `Edifier International Limited` 别名为 `Edifier` | `test_tui_helpers.py::test_ble_visible_line_counts_total_connectable_anonymous`、`::test_ble_vendors_line_annotates_folded_rotation_count` |
| **fix-tui-render-ambiguities** —— 帮助弹窗双列 `line()` 在任意标签长度下都在键/标签与描述间保留空格（`:<6` 是最小宽度，`Events` / `enter / i` 此前会贴在一起 → `Eventsstrip` / `iinspect`） | `test_tui_helpers.py::test_help_content_separates_label_from_description` |
| BLE 行 Name 列在 helper 没给名字时依次回落到 `type` / `device_class`，最后才显示 `(未知)`；Services 列只保留 service-category（不再重复展示 `type` / `device_class`） | `test_tui_helpers.py::test_ble_row_line_name_uses_helper_name_when_present`、`::test_ble_row_line_name_falls_back_to_type`、`::test_ble_row_line_name_falls_back_to_device_class`、`::test_ble_row_line_name_unknown_when_no_signal`、`::test_ble_label_summary_services_only` |
| `BLEPoller` 在 identifier graduate 到 PRESENT 时发 `BLEDeviceSeenEvent`（带 name 的广播和已连接外设不走 gate；匿名广播必须被持续观察至少 `presence_gate_s` 秒，默认 5s）；只有 graduate 过的 identifier 在 TTL 失效时才发 `BLEDeviceLeftEvent`；`presence_gate_s=0` 恢复「不防抖」契约；identifier 发完 left 之后再次 flap 进 `_devices` 又被 TTL 清掉，本会话内不再发任何事件 | `test_ble.py::test_poller_emits_seen_event_on_first_observation`、`::test_poller_does_not_re_emit_seen_for_known_identifier`、`::test_poller_emits_left_event_on_ttl_eviction`、`::test_poller_connected_peripheral_does_not_re_emit_seen`、`::test_poller_does_not_re_emit_left_after_identifier_returns_and_evicts_again`、`::test_poller_anonymous_advert_below_gate_emits_no_seen_no_left`、`::test_poller_anonymous_advert_graduates_after_gate_elapses`、`::test_poller_named_first_advert_bypasses_gate`、`::test_poller_connected_peripheral_bypasses_gate`、`::test_poller_presence_gate_zero_restores_no_debounce`、`::test_poller_pending_identifier_graduates_when_name_appears_in_later_advert` |
| **v1.8.0** —— `BLEPoller` 对隐私轮换 identifier 做聚类（指纹与 `merge_for_display` 完全一致：`(vendor_id, name)` 精确匹配 + RSSI ±10 dB 容差 + 服务 UUID Jaccard ≥ 0.5；`(vendor_id=None 且 name=None)` 不参与聚类）。每个 cluster 首个 identifier graduate 时发一次 `BLEDeviceSeenEvent`，只有所有成员都 TTL 失效后才发一次 `BLEDeviceLeftEvent`。代表 identifier = 第一个 graduate 的。部分成员离开静默。`DITING_BLE_EVENT_MERGER=0`（或 `BLEPoller(enable_cluster_merger=False)`）恢复 per-identifier 语义。`merge_for_display` 和 cluster index 共享模块级 `_RSSI_WINDOW_DB` / `_JACCARD_THRESHOLD` 常量 | `test_ble.py::test_cluster_one_iphone_rotating_four_identifiers_fires_one_seen_one_left`、`::test_cluster_two_devices_at_different_rssi_buckets_fire_separately`、`::test_cluster_presence_gate_failing_flit_does_not_claim_cluster`、`::test_cluster_disabled_via_env_restores_per_identifier_semantics`、`::test_cluster_partial_departure_silent`、`::test_cluster_lifetime_ends_then_device_returns_fires_fresh_seen`、`::test_cluster_fully_anonymous_devices_each_get_own_cluster`、`::test_cluster_fingerprint_constants_shared_with_merge_for_display`、`::test_cluster_representative_id_survives_when_first_member_evicts` |
| **v1.11.x 载荷融合** —— 转移事件合并器在 RSSI 之外新增强路径：非平凡的厂商载荷与某 cluster 锚点完全相同的 identifier 直接并入该 cluster（隐私轮换设备在 MAC 轮换中保持载荷不变），先于 RSSI 启发式尝试。排除 Apple（0x004C，其 Continuity 状态载荷是多设备共享的通用值）；跳过仅有 header 的载荷（`< _PAYLOAD_FUSE_MIN_HEXLEN`）；以并发活跃成员上限（`_PAYLOAD_FUSE_MAX_ACTIVE`）作为过度合并的兜底 | `test_ble.py::test_payload_fuses_identical_payload_ignores_rssi`、`::test_payload_fuses_different_payload_does_not_fuse`、`::test_payload_fuses_excludes_apple`、`::test_payload_fuses_respects_active_member_cap`、`::test_payload_fuses_skips_trivial_payload`、`::test_assign_to_cluster_fuses_rotation_by_payload_across_rssi_gap` |
| **events-cascade-census-fold** —— `BLEPoller` 把 cluster 代表的 `device_type` / `device_class` 复制到每个 `BLEDeviceSeenEvent` / `BLEDeviceLeftEvent`；在 poller 构造后 `_LAUNCH_WARMUP_S`（12.0s）窗口内 graduate 的广播设备 seen 带 `at_launch=True`，窗口外的 seen 带 `at_launch=False`，已连接外设的 seen 永远 `at_launch=False` | `test_ble.py::test_poller_seen_carries_device_type_and_class_from_representative`、`::test_poller_left_carries_device_type_and_class`、`::test_poller_seen_at_launch_true_inside_warmup_window`、`::test_poller_seen_at_launch_false_after_warmup_window`、`::test_poller_connected_peripheral_seen_never_at_launch` |
| **fix-analyze-output-zh** —— `analyze --for-llm` 的 bundle 摘要（`✓ 已写入 …`、4 步 LLM 工作流、匿名化提示 + 映射表头）、多文件 `Scope:` 头、以及 `--since` / `--ble-presence-gate` / `DITING_LAN_PROBE` 的 CLI 报错/警告在 `--lang zh` 下全部翻译；一个 AST 审计守卫断言 cli.py / analyze.py 里没有 `t()` 键落回英文 | `test_i18n.py::test_analyze_and_cli_output_strings_are_translated_in_zh` |
| `--ble-presence-gate D` CLI flag + `DITING_BLE_PRESENCE_GATE` 环境变量控制 `presence_gate_s`；CLI 优先于 env；空 env 回退到默认 5s；非法 env 警告后回退；`0` 是 `0s` 的快捷写法 | `test_cli.py::test_extract_ble_presence_gate_arg_parses_seconds_form`、`::test_extract_ble_presence_gate_arg_parses_equals_form`、`::test_extract_ble_presence_gate_arg_accepts_zero_shortcut`、`::test_extract_ble_presence_gate_arg_absent_returns_none`、`::test_extract_ble_presence_gate_arg_invalid_unit_exits`、`::test_resolve_ble_presence_gate_cli_wins`、`::test_resolve_ble_presence_gate_env_fallback`、`::test_resolve_ble_presence_gate_default_5s`、`::test_resolve_ble_presence_gate_blank_env_is_default`、`::test_resolve_ble_presence_gate_invalid_env_warns_and_defaults` |
| **v1.7.2** —— 轮换标识 name 守卫：BLE 行渲染器对所有匹配 `^[A-Za-z0-9+/=_-]{16,}$`（无空白字符、不以 `iPhone` / `iPad` / `Mac` / `AirPods` / `HomePod` / `Apple TV` / `Apple Watch` / `Beats` 开头）的 `BLEDevice.name` 替换为 `(rotating ID)`（英）/ `(临时标识)`（中）；BLE 详情弹窗在 name 非空时新增 `Raw name:` / `原始名称:` 一行保留原始字符串 | `test_tui_helpers.py::test_ble_looks_like_rotating_id_predicate_true_on_apple_continuity_shape`、`::test_ble_looks_like_rotating_id_predicate_true_on_huami_serial`、`::test_ble_looks_like_rotating_id_predicate_false_on_iphone_prefix`、`::test_ble_looks_like_rotating_id_predicate_false_on_whitespace_name`、`::test_ble_looks_like_rotating_id_predicate_false_on_short_name`、`::test_ble_looks_like_rotating_id_predicate_false_on_none`、`::test_ble_row_name_substitutes_rotating_id_placeholder`、`::test_ble_row_name_preserves_real_apple_device_name`、`::test_ble_detail_renders_raw_name_row_when_rotating_id`、`::test_ble_detail_omits_raw_name_row_when_name_none` |

### `companion-protocol`

桌面→移动端配对的权威线上契约。golden fixture 由真实的 `EventLogger`
生成，因此协议 payload 不会与桌面已写出的 JSONL 悄悄分叉。

| Requirement | 测试 |
|---|---|
| golden fixture + JSON Schema 可复现 —— 重新生成得到逐字节一致的已提交产物（不允许手改导致与写入器脱节） | `test_companion_protocol.py::test_committed_artifacts_match_generator`、`::test_event_schema_on_disk_matches_builder` |
| 漂移检查：每个 vendored 产物的 sha256 与 `manifest.json` 一致 | `test_companion_protocol.py::test_manifest_hashes_match_files` |
| fixture 覆盖每种线上事件类型；JSON Schema 每类型一个分支 | `test_companion_protocol.py::test_fixtures_cover_every_event_type`、`::test_json_schema_has_one_branch_per_type` |
| 事件 payload 复用已钉死的 JSONL 形状 —— 每行 fixture 都校验通过 | `test_companion_protocol.py::test_every_fixture_line_validates` |
| `validate_event` 对未知 type / 缺必填 / 多余字段 / 非法枚举 / 非法时间戳 / 非对象 全部 fail-closed | `test_companion_protocol.py::test_validate_rejects_unknown_type`、`::test_validate_rejects_missing_required`、`::test_validate_rejects_unknown_field`、`::test_validate_rejects_bad_enum`、`::test_validate_rejects_bad_timestamp`、`::test_validate_rejects_non_object` |
| 仅容忍受支持的版本；bool / str / 未知大版本一律拒绝 | `test_companion_protocol.py::test_supported_version` |
| 配对 payload 往返（URI ↔ 对象，32 字节密钥）；已提交 fixture 可解码；畸形 payload 抛错 | `test_companion_protocol.py::test_pairing_round_trip`、`::test_committed_pairing_fixture_decodes`、`::test_pairing_rejects_malformed`、`::test_encode_key_rejects_wrong_length` |
| 信封 build + validate；缺字段 / 非法 seq / 不支持版本 / 空 channel 时 fail-closed | `test_companion_protocol.py::test_envelope_build_and_validate`、`::test_envelope_validate_fails_closed` |
| APNs 触发为无内容（仅 `ch`/`n`/`c`）；每种可推送类型映射到粗粒度类别；`session_meta` 映射为 none；非法输入抛错 | `test_companion_protocol.py::test_trigger_is_content_free`、`::test_coarse_category_covers_pushable_types`、`::test_trigger_rejects_bad_input`、`::test_committed_trigger_fixture_shape` |
| 中继在存储前剥离明文 `push` 摘要兄弟字段 —— 只持久化 / 回传加密信封 | `relay/test/relay.test.js` “strips the cleartext push sibling before storing the envelope” |
| **forward-insights-over-companion** —— `insight` 线缆类型（v2）以嵌套 `detail` 对象校验，其内层键不受约束（`obj` 标签）；`detail` 可选；`severity` 枚举含 `critical`；非对象 detail / 非法 severity 失败关闭 | `test_companion_protocol.py::test_insight_validates_with_arbitrary_detail`、`::test_insight_detail_inner_keys_unconstrained`、`::test_insight_detail_is_optional`、`::test_insight_rejects_non_object_detail`、`::test_insight_rejects_bad_severity`、`::test_insight_critical_severity_accepted` |
| **forward-insights-over-companion** —— `PROTOCOL_VERSION` 2、`SUPPORTED_VERSIONS` {1,2}；按信封最小版本盖戳 —— 既有类型封 v1，仅 `insight` 封 v2 —— 故 v1-only 消费者只对 insight 信封弃权；v3 仍不支持 | `test_companion_protocol.py::test_supported_version`、`::test_envelope_validate_fails_closed`（v3 用例）、`test_companion_sender.py::test_seal_stamps_per_event_envelope_version` |
| **companion-v4-and-desktop-parity** —— `PROTOCOL_VERSION` 4（`SUPPORTED_VERSIONS` `{1,2,3,4}` 与 `relay/` 严格对齐）、静默 v4 事件（`desktop_status`、`checkup_result`、`command_ack`）、受限远程控制指令（`lan.refresh`、`lan.wol`、`device.alias`、`checkup.run`、`lan.port_scan`）及单播 WoL / 活跃私网 `/24` 端口扫描 fail-closed 门禁、`FamiliarityStore` 别名与三态信任、`LANDetailScreen` 内联 Ping/端口扫描/WoL/信任循环，以及 `OutageTracker` + `diting outages [--json]` | `test_stage2_protocol_v4_and_parity.py`（v4 协议与中继对齐、WoL/端口扫描安全门禁、别名/信任持久化与快照携带、v4 指令分发与 ack、断网记录器与 CLI、`LANDetailScreen` 交互） |

### `companion-bridge`

桌面发送端：配对 + 二维码、secretbox 封装、复用 watchdog 的推送策略、
有界中继队列，以及 `companion` CLI。sink 消费的是 JSONL 写入器产出的同一个
payload dict（经 `EventLogger` observer tap），因此转发的事件不会与日志分叉。

| Requirement | 测试 |
|---|---|
| sink 消费 JSONL 写入器产出的同一 dict（observer tap），无文件 sink 时也会触发 | `test_companion_sender.py::test_event_logger_observer_sees_exact_written_payload`、`::test_event_logger_observer_fires_without_a_sink` |
| 事件用 secretbox 封装并可往返；篡改 / 错误密钥 / 错误密钥长度 全部 fail-closed | `test_companion_sender.py::test_seal_open_round_trip`、`::test_open_rejects_tampered_ciphertext`、`::test_open_rejects_wrong_key`、`::test_seal_rejects_bad_key_length` |
| 配对状态可扫码、git 忽略持久化、跨重启单调推进 seq、解除配对时清除；路径遵循 `DITING_COMPANION_STATE` | `test_companion_sender.py::test_generate_state_is_well_formed`、`::test_state_save_load_round_trip`、`::test_next_seq_persists_monotonically`、`::test_load_absent_is_none_and_clear`、`::test_render_qr_produces_block_art`、`::test_default_state_path_env_override` |
| **harden-security-privacy-and-state-dir** —— companion/familiarity/inventory/scenes 默认路径迁移至 `~/.config/diting/`（支持 `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`），当且仅当旧 CWD 文件存在时自动回退；敏感文件（`diting-companion.json`、`.seq`、`diting-familiarity.json`、JSONL 日志、`~/.diting/` 会话）强制 `0600`/`0700` + 原子写；`next_seq()` 写入带 channel 作用域的独立 `.seq` 游标而非覆写 `diting-companion.json`，避免并发丢 `camera_enabled` | `test_paths.py::test_resolve_user_file_prefers_config_dir_with_cwd_fallback`、`::test_sensitive_files_enforce_private_permissions`、`test_companion_sender.py::test_next_seq_does_not_overwrite_concurrent_camera_enabled`、`::test_seq_cursor_ignores_stale_channel_after_repair`、`::test_clear_state_removes_seq_cursor` |
| 推送策略复用 watchdog：跳过非推送类型、在静默窗口内按目标合并、对 `rf_stir` 按置信度门控 | `test_companion_sender.py::test_policy_skips_non_pushable_types`、`::test_policy_silence_window_coalesces_same_target`、`::test_policy_distinct_targets_independent`、`::test_policy_rf_stir_confidence_gate` |
| 中继客户端按序冲刷、失败时停止并保序随后重试、溢出丢最旧并计数、转发粗粒度类别头 | `test_companion_sender.py::test_flush_sends_all_in_order_on_success`、`::test_flush_stops_and_preserves_order_on_failure`、`::test_queue_overflow_drops_oldest_and_counts`、`::test_category_header_forwarded` |
| **bound-companion-flush-batch** —— `flush(max_batch=N)` 至多发出 N 条信封（按 seq 升序），其余留在队列；触达上限属成功路径，归零 `consecutive_failures`；无参 `flush()` 仍一次排空。`flush_loop` 传入 `DEFAULT_FLUSH_BATCH`，故超过一个批次的积压会在连续多个周期内逐批排空至空，不丢不乱序 | `test_companion_sender.py::test_flush_max_batch_sends_at_most_n_in_order`、`::test_flush_max_batch_cap_resets_failure_counter`、`::test_flush_no_arg_still_drains_all`；`test_companion_runtime.py::test_flush_loop_drains_backlog_across_cycles` |
| **show-paired-mobile-count** —— 中继按 channel 跟踪在线：一次 pull upsert 一个不透明的按连接 key（TTL 90s）；`GET /presence` 仅返回计数 `{active, ttl_s, as_of}`；不同 IP 分别计数、重复去重、超 TTL 衰减、presence 读自身不计数、token 错/缺返回 403/401、解除配对清空。`RelayClient.fetch_presence` 解析该 dict，传输错误/非 2xx/坏 JSON/缺 active 时返回 None。`_format_presence_line` 渲染加载中 / 已连接（cyan、en 单复数、相对 `as_of`）/ 无连接（dim）/ 错误（yellow） | `relay/test/relay.test.js`（presence 套件）、`test_companion_sender.py::test_fetch_presence_parses_active_count`、`::test_fetch_presence_none_on_transport_error`、`::test_fetch_presence_none_on_bad_json`、`test_tui_helpers.py::test_presence_line_loading`、`::test_presence_line_connected_singular`、`::test_presence_line_connected_plural_with_age`、`::test_presence_line_zero`、`::test_presence_line_error` |
| sink 封装并入队可推送事件（可解密回原文）并推进 seq；非推送事件被拒且不推进 | `test_companion_sender.py::test_sink_seals_pushable_event_and_advances_seq`、`::test_sink_declines_non_pushable` |
| **add-familiarity-baseline** —— sink 在封装前剥离桌面本地字段（`familiarity`），使封装副本保持在 `companion-protocol` 内（移动端跑严格 `validate_event`）；不改调用方的 dict，JSONL 日志保留该字段 | `test_companion_sender.py::test_sink_strips_familiarity_before_sealing` |
| **add-event-salience** —— push policy 先过 salience 门：丢弃低于 `min_salience`（默认 `low`，`DITING_PUSH_MIN_SALIENCE` 覆盖）的事件，从而压制 `noise` 级的 habitual 到达；无 `salience` 字段的 payload 直接放行（no-op）；该门与既有静默窗口叠加。sink 另在封装前剥离 `salience` | `test_companion_sender.py::test_policy_salience_gate_suppresses_noise`、`::test_policy_salience_gate_passes_when_field_absent`、`::test_policy_salience_threshold_override`、`::test_policy_min_salience_reads_env`、`::test_sink_strips_familiarity_before_sealing`（现也断言 `salience` 被剥离） |
| 推送摘要按类型具体化，缺字段时退化为占位符再退化为类型名，绝不抛错 | `test_companion_sender.py::test_push_summary_is_specific_per_type`、`::test_push_summary_falls_back_to_a_label_then_type` |
| 明文摘要作为 `push` 兄弟字段随行而不改动信封；无内容可说时不带该字段 | `test_companion_sender.py::test_summary_rides_as_push_sibling_without_touching_envelope`、`::test_no_push_sibling_when_no_summary_or_category` |
| `companion` CLI 配对 / 状态 / 解除；未知动作退出码 2；relay URL 优先级（flag > env > default） | `test_companion_cli.py::test_pair_status_unpair_round_trip`、`::test_unknown_action_exits_2`、`::test_relay_url_precedence` |
| **companion-remote-camera** —— 桌面会话驱动：合法 `camera.start` 打开流并按序转发视频帧，keepalive 维持活性，`camera.stop` / 活性超时自动停止并关闭流，重放的 `cmd_id` 与过期的 `exp` 被忽略，打开流失败绝不残留半活跃会话 | `test_companion_camera.py::test_start_opens_stream_and_forwards_frames_in_sequence`、`::test_only_one_stream_per_session_on_repeated_start`、`::test_liveness_timeout_auto_stops_and_closes_the_stream`、`::test_keepalive_holds_the_session_open`、`::test_stop_command_ends_and_closes_the_stream`、`::test_replayed_and_stale_commands_are_ignored`、`::test_stream_open_failure_does_not_start_a_session` |
| **companion-remote-camera** —— sink 命令/媒体通道保持密钥封装（`drain_commands` 打开密封命令，`send_frame` 在独立媒体游标上密封媒体帧）；relay `poll_commands` GET `/command` 且失败退化为空，`post_media` POST `/media`；`camera_enabled` 状态标志可往返且向后兼容默认关闭；`_helper.camsnap` 映射退出码（0 ok / 3 denied / 5 restricted / 2 error）且坏 JSON → error；`companion camera on` 仅在授权通过时开启，拒绝时保持关闭并非零退出，`off` 清除标志 | `test_companion_camera.py::test_sink_drain_commands_opens_sealed`、`::test_sink_send_frame_uses_its_own_seq_not_the_event_cursor`、`::test_poll_commands_parses_and_hits_command_route`、`::test_poll_commands_degrades_to_empty`、`::test_post_media_hits_media_route`、`::test_camera_enabled_round_trips_and_defaults_false`、`::test_camera_enabled_back_compat_missing_key`、`::test_camsnap_ok`、`::test_camsnap_maps_exit_codes`、`::test_cli_camera_on_enables_after_ok_capture`、`::test_enable_camera_stays_off_on_failure`、`::test_cli_camera_off_disables` |
| **show-relay-unreachable** — `RelayClient.consecutive_failures`：尝试投递但一条都没发出去的 flush 计数 +1；任何成功发送（含部分成功）归零；空队列 flush 不动计数。副标题 chip 在连续失败 ≥ 3 时给待发文案追加 `relay 不可达` 标注；首次成功发送即清除 | `test_companion_sender.py::test_consecutive_failures_increment_on_failed_flush`、`::test_consecutive_failures_reset_on_partial_send`、`::test_idle_flush_leaves_failure_counter_unchanged`；`test_companion_runtime.py::test_subtitle_chip_unreachable_at_threshold`、`::test_subtitle_chip_plain_below_threshold`、`::test_subtitle_chip_recovers_after_successful_send` |
| `--no-companion` 从 argv 剥离并固定 `DITING_COMPANION=0`（单次自测静音）；未带时不设环境变量；该门控即使已配对也让 `build_sink` 失效 | `test_cli.py::test_no_companion_flag_sets_env_and_strips`、`::test_no_companion_flag_absent_leaves_env_unset`、`::test_no_companion_env_makes_build_sink_inert` |
| **self-test mute** —— 测试套件（`tests/conftest.py` 会话级 fixture）与 `scripts/tui_snapshot.py`（`run`，回归 + 探索两种模式）都强制 `DITING_COMPANION=0`，于是自测 / 审计运行绝不会把合成事件转发到开发者真实配对的手机（回归会向 DitingApp 注入合成的 roam/threat/insight 事件，否则会从 `diting-companion.json` 接上真实 sink）。转发类测试按需在单测里用 `monkeypatch.delenv` + 自带 state 路径 / 直接构造 `CompanionSink` 退出静音 | `test_companion_runtime.py::test_build_sink_when_paired`（对环境里已有的 `=0` 保持 hermetic）；（harness 侧；人工验证 —— 回归运行不推送任何东西） |
| **harden-companion-relay-and-camera-e2e** —— `DITING_COMPANION_PUSH_PRIVACY` 默认 `opaque`（省略明文 `push.body`，仅粗粒度类别门铃），设为 `summary` 时附加明文摘要；`RelayClient` 队列加锁、丢弃永久 4xx 毒丸信封（`400`/`404`/`413`/`422`）避免队头阻塞（保留 `401`/`403`/`408`/`429`/`5xx`/`0` 重试），并在 CLI/TUI `unpair`/`re-pair` 时尽力调用 `DELETE /v1/channel/{id}` | `test_companion_sender.py::test_sink_push_privacy_defaults_opaque_and_honours_summary_env`、`::test_flush_drops_permanent_4xx_poison_pill_and_continues`、`::test_flush_retries_transient_429_and_401`、`::test_delete_channel_hits_delete_route_and_tolerates_404`、`test_companion_cli.py::test_unpair_and_repair_call_delete_channel` |
| **harden-companion-relay-and-camera-e2e（relay）** —— 中继校验请求体大小上限（事件/指令/APNs >64 KiB、媒体 >512 KiB 返 `413`）、严格正则校验 APNs hex `deviceToken` 并在 APNs 返回 `410`/`400 BadDeviceToken` 时清除失效 token、`CATEGORIES` 补齐 `"insight"`、幂等重试插入 0 行时不重复推 APNs、`handleQueueDrain` 单语句 `DELETE ... RETURNING` 原子化、`/media` 改为 30s TTL + 最新帧覆盖、`/command` 写入前清过期行并覆盖冲突、Cron `scheduled()` 定时清理过期记录 | `relay/test/relay.test.js`（请求体上限、APNs token 校验与失效清理、`"insight"` 类别、幂等重试不重复推送、最新帧媒体与指令冲突覆盖、Cron 定时清理） |
| **harden-companion-relay-and-camera-e2e（remote-camera）** —— `CamStream` 独立进程组启动（`start_new_session=True`）并在 `close()` 时回收整个进程组；`CameraSessionDriver` 加锁、提供 `stop()`、裁剪并透传 `camera.start.args`、在启停时发密封 `camera_session` `insight` 审计事件（不含帧字节）、在 `command_poll_loop` 取消 / TUI 退出 / 重载 / 外部 `camera off` 全路径停机并实时监听磁盘 `camera_enabled` 变更 | `test_companion_camera.py::test_driver_stop_closes_stream_and_is_idempotent`、`::test_driver_clamps_and_forwards_start_args`、`::test_driver_emits_camera_session_start_and_stop_audit_events`、`::test_camstream_starts_new_session_and_kills_process_group`、`test_companion_runtime.py::test_command_poll_loop_stops_camera_on_cancel_and_disk_disable` |
| **companion-feedback-and-lan-snapshot** —— v3 协议扩展 `familiarity.trust` / `alert.mute`（`duration_s <= 0` 立即解除静默）控制指令与静默 `lan_snapshot` 事件（`coarse_category == None`，不触发 APNs 推送）；`FamiliarityStore` 向后兼容持久化 `trusted`（自动归为 `habitual`）与 `muted_until`；`PushPolicy` 遵守静音窗；`CameraSessionDriver` 在防重放保护下即使摄像头关闭也分发反馈指令；`LanSnapshotThrottle` 限流去重静默发布 LAN 快照 | `test_companion_feedback_and_lan.py::test_protocol_validates_feedback_commands_and_lan_snapshot`、`::test_familiarity_trust_and_mute_persist_across_reload`、`::test_push_policy_suppresses_muted_alerts`、`::test_apply_feedback_command_trusts_and_mutes`、`::test_driver_dispatches_feedback_commands_with_replay_guard`、`::test_lan_snapshot_builder_and_throttle_emit_silently` |
| **relay-do-wss-and-multi-push** —— 中继提供按频道隔离的 SQLite Durable Object WebSocket（`GET /v1/channel/:id/ws?role=desktop\|mobile`），实时广播事件/指令/媒体帧、将在线移动 WS 计入 `/presence` 并在解绑时断开；`push_devices` 表支持多手机扇出带 `mutable-content: 1`（`insight` 自动带 `time-sensitive`）的 APNs 推送、逐一清理失效 token 并在 `X-Diting-Silent: 1` 时跳过推送；桌面默认域名切至 `https://diting-relay.ccy.dev` 并提供零依赖 asyncio RFC 6455 唤醒客户端（断开平滑回退 HTTP 轮询） | `relay/test/relay.test.js`（多设备 APNs + 静默头 + Durable Object WS 套件）、`test_companion_ws.py::test_default_relay_url_and_ws_url_and_silent_header`、`::test_encode_and_read_frame_round_trip`、`::test_run_ws_session_handshake_ping_pong_and_command_message` |
| **companion-push-noise-control** —— `PushPolicy` 将高频发现事件（`bonjour_service_seen`、`ble_device_seen`、`lan_host_dhcp_rotation`、`roam`、`network_change`）、`at_launch` 启动预热、`low` 显著度 `lan_host_seen` 及切网后 30 秒预热窗内的 `lan_host_seen` 降级为静默同步（`X-Diting-Silent: 1`），仅保留 `insight`、`rf_stir`、`loss_burst`、`latency_spike`、`link_state` 与陌生主机有声推送；中继为非 `insight` 推送附带按类折叠的 `apns-collapse-id`（`insight` 不折叠），并在 `GET /v1/channel/:id` 支持受限的 `?limit=<N>` 参数 | `test_companion_sender.py::test_policy_classifies_discovery_chatter_and_warmup_as_silent`、`::test_sink_sends_silent_header_for_bonjour_and_at_launch_but_audible_for_insight`；`relay/test/relay.test.js`（APNs collapse-id 与受限 pull limit） |

### `headless-capture`

| Requirement | 测试 |
|---|---|
| **headless-capture-engine** —— `CaptureEngine` 在 UI 之下只构造被请求的传感器（无 Textual/widget 引用）；`wifi,rf,ble` 集合构造 Wi-Fi + environment + BLE 而不构造 LAN/mDNS | `test_capture.py::test_engine_constructs_only_requested_sensors`、`::test_engine_has_no_widget_coupling` |
| **headless-capture-engine** —— 每个 poller 的 transition 路由到对应的 `EventLogger.emit_*`（BLE seen/left、LAN seen/left/dhcp-rotation、Bonjour seen/left、network_change）；输出行与 TUI `--log` schema 字节兼容并能过一遍 `analyze` | `test_capture.py::test_transition_routes_to_emit`、`::test_capture_roundtrips_through_analyze` |
| **headless-capture-engine** —— `session_meta.monitors` 反映实际启动的传感器（请求了但不可用 → inactive；绝不硬编码） | `test_capture.py::test_manifest_reflects_active_set`、`::test_unavailable_sensor_marked_inactive` |
| **headless-capture-engine** —— 优雅降级：无法启动的传感器跳过并在 stderr 提示一行，其余继续；运行时 poller 报错被隔离在其消费者内；stdout JSONL 永不中断 | `test_capture.py::test_missing_ble_helper_skips_ble_others_continue`、`::test_runtime_poller_error_isolated` |
| **headless-capture-engine** —— Bonjour poller 先于 LAN 构造并共享给它（LAN 保留 Bonjour 富化）；latency 在首个网关上延迟绑定，网关变化时重建并发 `network_change` | `test_capture.py::test_bonjour_shared_into_lan`、`::test_network_change_on_gateway_shift` |
| **headless-capture-engine** —— 限时干净退出：取消并 await 消费者、停止 bonjour+lan、flush familiarity、关闭 logger；无遗留任务 | `test_capture.py::test_teardown_cancels_tasks_and_closes_logger` |
| **harden-24x7-stability-and-distribution** —— `CaptureEngine` 接入 `InsightEngine` + `ThreatEngine` + 定时 `FamiliarityStore.flush()` + `rf_stir.magnitude_db`；`EventLogger.to_path()` 支持按体积轮转并保持 `0600`；`BLEPoller`、`EnvironmentMonitor`、`SilenceClock`、`EventsPanel` 与全部 poller 队列设有上限；`lan._ping_one` 取消时回收子进程并重抛 `CancelledError`；`_watchdog._macos_notify` 超时 kill 子进程；`SessionStore` 校验 `pid_start_time` 防 PID 复用误杀；`sanitize_text` 在采集边界清洗 ANSI/控制字符；`update.py` 拉取 tag 锁定 `install.sh` 并支持 CN 镜像回退、`install.sh` 替换失败自动回滚 | `test_capture.py::test_capture_engine_wires_insights_threats_and_rf_stir_magnitude`、`test_event_log.py::test_event_logger_rotates_on_max_bytes_with_0600`、`test_event_log.py::test_sanitize_text_strips_ansi_and_control_chars_keeps_cjk`、`test_lan.py::test_ping_one_kills_subprocess_and_reraises_cancelled`、`test_watchdog.py::test_macos_notify_kills_timed_out_subprocess`、`test_watchdog.py::test_silence_clock_bounds_entry_count`、`test_sessions.py::test_pid_start_time_mismatch_prevents_killing_reused_pid`、`test_update.py::test_run_installer_fetches_tag_pinned_url_with_mirror_fallback` |
| **sync-protocol-and-ble-golden-fixtures** —— `companion/protocol/_generate.py` 生成受 `manifest.json` 校验的 `fixtures/ble-decoder-fixtures.json` 并覆盖全部 BLE 解码器与 `detect_advertisement()`；`scripts/sync_protocol.py` 将协议与 BLE/OUI 数据表同步至同级移动仓并支持 `--check` 漂移检测；`ble.py:merge_for_display()` 回移非 Apple 同载荷跨 RSSI 轮转合并（受 `_PAYLOAD_FUSE_MAX_ACTIVE` 上限保护） | `test_decoders.py::test_golden_ble_decoder_fixtures_match_runtime`、`test_ble.py::test_merge_for_display_fuses_non_apple_identical_payload_across_rssi_drift`、`test_sync_protocol.py::test_sync_protocol_copies_artifacts_and_detects_drift` |
| **ble-deep-identification** —— 通过 `update_vendors.py` / `sync_protocol.py` 离线打包并同步官方 Bluetooth SIG `bluetooth_appearances.json`；`detect_advertisement()` 识别 Apple AirPods/Beats 精确型号（`0x07`）、小米 MiBeacon（`FE95`）、Google Fast Pair（`FE2C`）、Matter（`FFF6`）、BTHome（`FCD2`）、SwitchBot（`FD3D`）、青萍（`FDCD`）及标准 GATT 品类（`1812` HID、`180D` 心率、`1826` 健身、`184E/1852/1853` LE Audio）；新增不抛错解码器输出 `apple_proximity.*`、`mibeacon.*`、`fast_pair.*`、`bthome.*` 与 `matter.*` 并纳入黄金夹具 | `test_ble_deep_identification.py::test_load_appearances_resolves_standard_codes`、`::test_apple_proximity_pairing_model_and_battery`、`::test_mibeacon_decodes_product_model_and_mac`、`::test_fast_pair_discoverable_and_account_filter`、`::test_bthome_v2_decodes_battery_temp_humidity`、`::test_matter_commissioning_decodes_vid_pid_discriminator`、`::test_standard_gatt_and_128bit_uuids_classify_cleanly`、`::test_new_decoders_abstain_on_malformed_input` |
| **tui-package-and-list-panel** —— `src/diting/tui/` 包拆出无 Textual 依赖的纯算法模块 `scoring.py` 与统一 `BaseListPanel`（`list_panel.py`）；键盘移动选区通过 `scroll_selection_into_view()` 自动滚动跟随且后台刷新不劫持手动滚动；隐藏面板（`display == False`）跳过 `update_*` 重绘直至切回可见 | `test_tui_helpers.py::test_base_list_panel_scrolls_selection_into_view_without_hijacking_manual_scroll`、`test_tui_helpers.py::test_tui_scoring_module_has_no_textual_imports`、`test_tui_smoke.py::test_hidden_list_panels_skip_redraw_until_shown` |

### `capture-sessions`

| Requirement | 测试 |
|---|---|
| **capture-sessions** —— `SessionStore` 从 `DITING_STATE_DIR`（否则 `~/.diting`）解析状态目录；记录存于其下，任意 CWD 都能找到；目录懒创建；capture/stderr/record 路径布局 | `test_sessions.py::test_state_dir_override`、`::test_records_found_from_other_cwd`、`::test_lazy_dir_creation` |
| **capture-sessions** —— 记录 CRUD + 名称校验 `[A-Za-z0-9._-]+`；读取/列出/删除单条 JSON 记录；非法名称被拒 | `test_sessions.py::test_record_round_trip`、`::test_invalid_name_rejected` |
| **capture-sessions** —— 实时状态推导：存活 pid → `running`；记录写 running 但 pid 已死 → `exited`/`crashed`（绝不假报 running）；`stop` 标记 `stopped` | `test_sessions.py::test_status_running_for_live_pid`、`::test_status_exited_for_dead_pid` |
| **capture-sessions** —— `start` 以 `python -m diting stream …` detached 派发（独立进程组、stdout=DEVNULL、stderr→日志文件）并写记录；仍在运行的同名被拒（exit 2） | `test_sessions.py::test_start_spawns_expected_argv`、`::test_start_duplicate_running_rejected` |
| **fix-capture-frozen-spawn** —— 冻结安装下 `build_argv` 派发 `[sys.executable, "stream", …]`（不带 `-m diting`）：冻结二进制里 `sys.executable` 就是 `diting` 自身，会把 `-m` 当未知子命令拒绝（"unknown subcommand '-m'" → detached stream 打印 --help 后立即退出、capture 为空）；源码 / `uv run` 仍用 `-m diting` | `test_sessions.py::test_build_argv_frozen_omits_dash_m`、`::test_start_spawns_expected_argv`（非冻结路径） |
| **capture-sessions** —— `stop(name/all)` 给 pid 发 SIGTERM 并标记 stopped（对已停止幂等）；集成：起一个真实 detached 进程，list 看到 running，stop 把它结束 | `test_sessions.py::test_stop_signals_and_marks`、`::test_stop_already_stopped_is_ok`、`::test_start_list_stop_integration` |
| **capture-sessions** —— `tail` 返回最后 K 行 JSONL（原样、可管进 jq） | `test_sessions.py::test_tail_last_k_lines` |
| **capture-sessions** —— `diting stream` 安装 SIGTERM 处理器 → 引擎 teardown flush + 关闭 logger，exit 0（完整不截断）；SIGINT 不变 | `test_sessions.py::test_stream_sigterm_closes_logger_cleanly` |
| **capture-sessions** —— `capture` 是清单里可派发的规范动词；`capture --help` 列出动作；`list`/`status` 支持 `--json` | `test_cli.py::test_capabilities_lists_capture_verb`、`::test_capture_help_lists_actions` |

### `permission-setup`

| Requirement | 测试 |
|---|---|
| **installer-permission-setup** —— `permission` 模型：`is_ready` 需要 Location+Bluetooth（Notifications 尽力而为）；`settings_pane_url` 把每个授权映射到其隐私面板 | `test_setup.py::test_is_ready_requires_location_and_bluetooth`、`::test_settings_pane_url_per_permission` |
| **installer-permission-setup** —— `diting setup --json` 输出单个 `{location,bluetooth,notifications,ready}` 对象（旧 helper 无法验证时 notifications 为 `null`），且非阻塞（绝不打开 bundle） | `test_setup.py::test_setup_json_emits_state`、`::test_setup_json_notifications_unknown`、`::test_setup_json_never_opens_bundle` |
| **installer-permission-setup** —— 非交互（非 TTY）`setup` 只探测一次，缺必需授权时 exit 1；helper 缺失时 exit 1 且为结构化错误（无 traceback） | `test_setup.py::test_setup_noninteractive_exit_1_when_not_ready`、`::test_setup_helper_missing_exits_1` |
| **installer-permission-setup** —— `_helper.has_notification_permission`（notification-status exit 0）+ `has_notification_status_subcommand`（`--help` grep） | `test_setup.py::test_notification_probes` |
| **installer-permission-setup** —— `setup` 是清单里可派发的规范动词；`setup --help` 打印用法 + 退出码 | `test_cli.py::test_capabilities_lists_setup_verb`、`::test_setup_help_exits_zero` |
| **installer-permission-setup** —— helper 暴露 `notification-status` 探测子命令（仅退出码；列于 `--help`） | （helper 侧；对重建后的 bundle 人工验证 —— Notifications 被拒时 exit 3） |
| **setup-non-prompting-poll** —— `setup` 用只读探测验证，其轮询绝不触发 TCC 弹窗（慢读时不堆叠）；`permission.probe` 在 helper 支持时优先用 `location-status`/`bluetooth-authorization`，旧 helper 上回退到功能性探测 | `test_setup.py::test_probe_prefers_readonly_when_supported`、`::test_probe_falls_back_when_readonly_absent`、`::test_readonly_probe_helpers` |
| **setup-non-prompting-poll** —— `setup` 抑制场景探测横幅，使安装 / 权限输出聚焦 | `test_setup.py::test_setup_suppresses_scene_banner` |
| **setup-non-prompting-poll** —— helper 暴露只读 `location-status`（CLLocationManager.authorizationStatus）+ `bluetooth-authorization`（CBManager.authorization）探测 —— 不弹窗、不开无线；列于 `--help` | （helper 侧；人工验证 —— 刚重建（cdhash 变）时两者均 exit 4 / notDetermined，未触发弹窗） |
| **setup-distinguish-denied** —— `permission.probe` 返回 Location/Bluetooth 的状态字符串（`authorized`/`denied`/`not_determined`/`restricted`/`unknown`）；`setup` 对待答（`not_determined`）的授权保持等待，仅对已settled的拒绝路由到系统设置 —— 绝不把还没回答的弹窗误标为 denied（v2.0.1 全新安装 / 新 cdhash 的回归）；`--json` 仍映射为布尔 | `test_setup.py::test_probe_prefers_readonly_when_supported`、`::test_probe_falls_back_when_readonly_absent`、`::test_pending_is_distinct_from_denied`、`::test_setup_json_maps_pending_to_false` |
| **polish-setup-ux** —— `setup` 的弹窗启动前预检给 `permission.probe` 传一个短 `settle`（→ `location_status(settle=…)` 设置 `DITING_LOC_SETTLE`），使窗口不被 4 秒的定位 settle 拖住；`--json` / 非交互保留准确的默认 settle | `test_setup.py::test_probe_threads_settle_to_location`、`::test_location_status_settle_sets_env`、`::test_setup_json_uses_default_settle` |
| **polish-setup-ux** —— `DITING_SETUP_INDENT=<n>` 把 `setup` 的人类输出左侧填充 n 个空格（安装器对齐）；缺失/不可解析 → 不缩进；`--json` 永不缩进 | `test_setup.py::test_setup_indent_pads_human_output`、`::test_setup_indent_absent_no_pad`、`::test_setup_json_never_indented` |
| **installer-permissions-step** —— 通知按「状态」读取（`_helper.notification_status` 走 notification-status 退出码；`permission.probe` 返回状态字符串，旧 helper 返回 None）；`setup` 的实时状态显示全部三项权限，且在所需授权到位后，对尽力而为的通知弹窗等待一个有界的宽限期使其 settle（待答显示为 `waiting` 而非 denied）再汇报；`--json` 把状态收敛为布尔 | `test_setup.py::test_notification_status_string_probe`、`::test_probe_notifications_is_status_string`、`::test_setup_json_notifications_status_maps_to_bool`、`::test_setup_waits_for_notifications_to_settle` |

### `cli`

| Requirement | 测试 |
|---|---|
| `diting` 不带子命令 → 启动 TUI | (人工 — App boot 由 `test_tui_smoke.py::test_app_boots_and_quits` 间接覆盖) |
| **agent-cli-foundation** —— 面向 agent 的动词为 `status` / `scan` / `stream` / `calibrate` / `analyze` / `companion` / `capabilities`（+ 默认 TUI）；`once`/`watch`/`monitor` 作为弃用别名转发，并在 stderr 打印一行提示（`diting: 'once' is deprecated; use 'status'`） | `test_cli.py::test_canonical_verbs_dispatch`、`::test_deprecated_alias_forwards_to_canonical`、`::test_alias_notice_on_stderr_only` |
| **add-update-command** —— `diting update` 自更新：`update.version_tuple`/`is_newer` 按数字比较（v 前缀不影响）；`fetch_latest_tag` 读取 GitHub releases API；`run_installer` 拉取 `install.sh` 并以 `bash -s` 执行，把 `DITING_VERSION` 钉到解析出的 tag。`--json` → `{current,latest,update_available}`（不安装，exit 0）；`--check` → 仅汇报；默认 → 有新版则安装、否则提示已最新；网络/解析失败 → exit 1（`--json` 下为 `{"error","code"}`）。`update` 是规范动词（像 `setup` 一样抑制横幅） | `test_update.py::test_version_tuple_and_is_newer`、`::test_fetch_latest_tag_parses_tag_name`、`::test_update_json_reports_available`、`::test_update_check_does_not_install`、`::test_update_already_latest_exits_0_without_install`、`::test_update_installs_when_newer_pinning_tag`、`::test_update_network_failure_exits_1`、`::test_run_installer_pins_version_and_runs_bash`；`test_cli.py::test_canonical_verbs_dispatch` |
| **usage-lists-all-verbs** —— 顶层 `diting --help`（`_usage`）列出每一个规范动词（含 `capture` / `setup` / `update`），绝不只列子集 —— 防止把三个最新动词从 `--help` 漏掉的漂移；README（中英文）的 agent 段落列出当前支持 `--json` 的动词与不走 TUI 的子命令集 | `test_cli.py::test_usage_lists_every_canonical_verb` |
| **agent-cli-foundation** —— `capabilities` 输出清单：`--json` 带 `schema_version`、`commands[]` 数组（每项 `{name,summary,output,exit_codes,flags:[{name,type,default,repeatable}]}`）、`deprecated_aliases` 映射；规范动词的 `commands[].name` 集合与可派发的规范动词集合相等（两边都无孤项） | `test_cli.py::test_capabilities_manifest_shape`、`::test_capabilities_covers_every_canonical_verb`、`::test_capabilities_lists_deprecated_aliases` |
| **agent-cli-foundation** —— `scan` 一次性快照：`--wifi` / `--ble` 选择传感器（默认两者），`--duration` 限定 BLE 窗口；Wi-Fi 走 helper scan，BLE 走已注册解码器；某传感器失败时为该传感器返回 `{"error",...}` 而不影响另一个 | `test_cli.py::test_scan_wifi_only_json`、`::test_scan_default_runs_both`、`::test_scan_sensor_error_is_structured` |
| **headless-capture-engine** —— `scan` 新增 `--lan` / `--mdns` 一次性传感器（短暂扫一轮 → 取最新快照，按传感器返回结构化错误）；JSON 只含被请求的传感器键 | `test_cli.py::test_scan_lan_json_keying`、`::test_scan_mdns_json_keying`、`::test_scan_lan_error_is_structured` |
| **headless-capture-engine** —— `stream --sensors a,b,…` 选择引擎传感器（`wifi`/`latency`/`rf`/`ble`/`lan`/`mdns`/`all`）；默认 `wifi,latency,rf`（无旗标的 stream 行为不变）；未知 token → 用法错误（exit 2）；`capabilities` 清单带上新的 `--sensors` 旗标 | `test_cli.py::test_stream_sensors_default`、`::test_stream_sensors_all_parses`、`::test_stream_sensors_unknown_token_exits_2`、`::test_capabilities_lists_sensors_flag` |
| **agent-cli-foundation** —— `--duration`（`scan`/`stream`）与 `--since`（`analyze`）共用一套语法：`<int>` 秒或 `<int>` + `s`/`m`/`h`；无法解析的值是用法错误（exit 2）并指出旗标名 | `test_cli.py::test_duration_grammar_suffix_forms`、`::test_duration_bad_value_exits_2` |
| **agent-friendly-cli** —— 顶层守卫：未捕获异常 → stderr 一行 `diting: <msg>` + exit 1（绝不抛 traceback）；`DITING_DEBUG=1` 重新抛出；`SystemExit` 退出码透传；`--json` 下错误为 JSON 对象 | `test_cli.py::test_main_guard_turns_exception_into_clean_message`、`::test_main_guard_debug_reraises`、`::test_main_guard_passes_systemexit_code_through`、`::test_main_guard_emits_json_error_under_json` |
| **agent-friendly-cli** —— `--for-llm` 改为布尔（不再吞掉输入日志 —— 即上报的崩溃）；`-o` 给输出 `.md` 文件或目录（隐含 `--for-llm`）；`-o` 是已存在的非 `.md` 文件 → 用法错误（exit 2） | `test_cli.py::test_for_llm_is_boolean_does_not_eat_input`、`::test_for_llm_out_path_is_a_non_md_file_is_usage_error`、`test_analyze.py::test_for_llm_writes_single_combined_file` |
| **agent-cli-foundation** —— 各 read 命令经同一个写出器统一支持 `--json`：`analyze` 输出 `report_to_dict`（键即使在 `--lang zh` 下也保持英文）；`status` 输出 `{backend,permission_state,associated,connection}`；`scan` 按传感器键输出 `{wifi:[…],ble:[…]}`；`stream` 输出规范事件日志 JSONL 行；`capabilities` 输出清单；stdout 保持纯净（chrome / 弃用提示 / 报错 → stderr；错误为 `{"error","code"}`）；`connection_to_dict` 往返 | `test_cli.py::test_analyze_json_is_pure_parseable_document`、`::test_analyze_json_keys_stay_english_under_zh`、`::test_status_json_snapshot`、`::test_scan_wifi_only_json`、`::test_alias_notice_on_stderr_only`、`::test_connection_to_dict_round_trips`、`test_analyze.py::test_report_to_dict_is_json_serializable_with_stable_keys` |
| **agent-cli-foundation** —— 每个子命令 `--help` 带 EXAMPLES + `--json` 说明，由支撑 `capabilities` 的同一张描述符表生成；顶层 `--help` 声明退出码约定（0 ok / 1 runtime（含 `status` 未关联）/ 2 usage）并指向 `diting capabilities`；CLI help 英文专用 | `test_cli.py::test_subcommand_help_prints_and_exits_zero`、`::test_top_level_help_states_exit_codes_and_points_at_capabilities` |
| `--lang en|zh` 优先于 env / locale | `test_i18n.py::test_resolve_cli_override_wins_over_env`、`::test_resolve_no_override_uses_env`、`::test_resolve_rejects_unknown_cli_value` |
| `--log [PATH]` 启用 JSONL 日志，可省略路径 | `test_event_log.py::test_default_log_path_is_timestamped_jsonl`、`::test_resolve_log_path_cli_no_value_uses_default`、`::test_resolve_log_path_cli_explicit_path_wins`、`::test_resolve_log_path_env_auto_uses_default`、`::test_resolve_log_path_env_blank_disables`、`::test_extract_log_arg_no_value_returns_sentinel` |
| 用了 `--log` 时退出印 analyze 提示 | (gap — 退出 hint 字符串没有自动化断言) |
| `diting stream` stdout 只发规范事件日志 JSONL（接替 `monitor` 的无头角色）；`--duration` 限定运行时长 | `test_event_log.py::test_to_path_writes_appendable_jsonl`（事件格式）；banner-cleanliness 是人工 |
| `--config <PATH>` 覆盖 aps.yaml 搜索路径 | `test_network.py::test_resolve_config_path_env_override_wins`、`::test_resolve_config_path_no_env_falls_through_to_default` |
| `--notify` 在默认 TUI 子命令与 `stream` 上都可用（也经 `monitor` 别名） | `test_tui_smoke.py::test_app_with_notify_calls_watchdog_on_event`（TUI wire-up）；`test_watchdog.py::test_maybe_notify_fires_for_latency_spike`（stream wire-up）；旗标解析 review-enforced |
| `--version`（或 `-V`）打印 `diting <版本号>` 后退出 0，在 locale / TUI / helper 之前短路 | `test_cli.py::test_version_flag_prints_running_version`、`::test_version_flag_short_dash_v`、`::test_version_short_circuits_before_locale` |
| **v1.8.0** —— 启动 splash 渲染先于 `_ensure_helper_ready` 的 TCC 探测：所有帧的行 / 列数与 `_LOGO_MARK_ART` 一致；相邻帧相差 ≤ 2 个 cell（保持轮廓）；Tier A 交互式 TTY → Rich `Live` 渲染节奏状态行；Tier B 窄 TTY（< 30 列）→ 静态帧 + `\r` 覆盖；Tier C 非 TTY → 一行 `diting starting...`；探测返回 falsy 时标 `[✗]`；探测抛异常时 teardown 后重抛；ZH locale 渲染翻译后的状态标签 | `test_splash.py::test_frames_share_row_and_column_count`、`::test_adjacent_frames_differ_by_at_most_two_cells`、`::test_run_with_splash_tier_c_non_tty`、`::test_run_with_splash_tier_b_narrow`、`::test_run_with_splash_tick_sequence`、`::test_run_with_splash_callable_falsy_marks_step_failed`、`::test_run_with_splash_callable_raising_reraises_after_teardown`、`::test_run_with_splash_zh_locale`；`test_cli.py::test_ensure_helper_ready_drives_splash_for_two_tcc_probes` |
| **cli-lazy-command-package** —— `diting.cli` 拆分为模块化命令包（`registry`/`args`/`sensors_cmd`/`analyze_cmd`/`companion_cmd`/`capture_cmd`/`setup_cmd`/`main`），惰性加载 `MacOSWiFiBackend` 并仅在 TUI 与 `stream` 时触发 `_resolve_scene_at_startup`；`--help`、`capabilities`、`analyze` 不导入 `diting.macos_backend` 也不探测 scene | `test_cli.py::test_non_sensor_commands_do_not_import_macos_backend`、`::test_non_sensor_commands_defer_scene_resolution` |
| **stable-id-replay-troubleshoot** —— `FamiliarityStore.stable_id_for` 使用本地 `0600` 盐生成截断 HMAC `stable_id`（归属 `LOCAL_ONLY_FIELDS` 不上行 companion 线协议、`_ble_stable_key` 优先采用、`--anonymize` 脱敏）；`diting replay` 按时间排序/过滤/回放 JSONL 日志（终端与 `--json`，不导入 CoreWLAN）；`diting troubleshoot <zoom\|slow\|roam>` 对日志或实时快照输出结构化诊断结论（`ok`/`warn`/`critical`） | `test_replay_troubleshoot.py::test_stable_id_hmac_is_salted_deterministic_and_local_only`、`::test_event_log_stamps_stable_id_and_analyzer_prefers_it`、`::test_anonymizer_scrubs_stable_id`、`::test_replay_filters_sorts_and_limits_jsonl`、`::test_replay_human_timeline_output`、`::test_troubleshoot_zoom_log_detects_loss_and_jitter`、`::test_troubleshoot_slow_live_detects_weak_phy_and_snr`、`::test_troubleshoot_roam_log_detects_sticky_and_drops`、`::test_troubleshoot_unknown_scenario_exits_2` |

### `environment-monitor`

| Requirement | 测试 |
|---|---|
| σ 阈值用命名常量 | (review-enforced — STIR 图例渲染时从 `DEFAULT_SPIKE_RATIO` / `DEFAULT_SPIKE_MIN_DB` 拿值；`test_environment.py::test_sigma_above_threshold_fires_event` 间接验证常量被正确串起来了) |
| 必须同时超 ratio 和绝对 floor 才触发 | `test_environment.py::test_sigma_above_threshold_fires_event`、`::test_sigma_below_threshold_no_event` |
| 每个 AP 归三档 fusion mode | `test_environment.py::test_co_located_vs_spatial_channel_classification`、`::test_redundancy_fusion_makes_two_co_located_events_high_confidence`、`::test_single_co_located_event_is_medium_confidence`、`::test_spatial_channel_event_uses_ap_location_label`、`::test_aps_below_minus_85_excluded` |
| Cooldown + rearm 防止重复事件 | (cooldown 仍由 fusion-confidence 测试间接覆盖) |
| **debounce-rf-stir-rearm** —— re-arm 需要扰动结束的「正向且持续」的证据：σ 不可计算（spike 窗样本不足——扫描节奏的邻居 AP）不 re-arm，故一段持续 episode 只触发一次而非每个 tick 重报；单次偶发的低 σ 读数不 re-arm；只有可计算的 σ < `DEFAULT_REARM_DB` 持续 `DEFAULT_REARM_DEBOUNCE_S` 才 re-arm，使真正独立的后续扰动能再次触发 | `test_environment.py::test_undersampled_neighbour_stir_fires_once_not_per_tick`、`::test_fluke_low_reading_does_not_rearm`、`::test_sustained_quiet_rearms_for_a_separate_disturbance` |
| 校准从文件加载 | `test_environment.py::test_calibration_overrides_adaptive_baseline`、`::test_calibration_round_trip`、`::test_load_calibration_returns_empty_dict_on_missing_file` |
| 措辞：相关性，不是「有人」 | (review-enforced — `i18n.py` 没有任何字符串断言 "person" / "motion" / "presence") |
| `RFStirEvent` 在触发时把当前 `Connection.ssid` 带进事件 | `test_environment.py::test_rf_stir_event_carries_ssid_from_current_connection` |
| **fix-familiarity-tz-mismatch**（加固）—— monitor 在边界规范化时间戳（naive 视为本地时间）：naive/aware 混合 `ingest` 加 aware 的 `fire_events` / `aggregate_sigma` / `baseline_summary` 绝不抛错；所有运行时生产者（`Connection` / `ScanResult` / `LatencySample` / `NetworkChangeEvent`）现在统一打 aware-local 时间戳 | `test_environment.py::test_mixed_naive_aware_timestamps_do_not_raise` |

### `scenes`

| Requirement | 测试 |
|---|---|
| 四个 canonical 场景名（`home` / `office` / `public` / `audit`）；默认 `home`；CLI > env > default 优先级；空 env 退到 default；非法 env 警告并退到 default；非法 CLI 报错 | `test_scene.py::test_valid_scenes_returns_exactly_four_canonical_names`、`::test_default_scene_is_home`、`::test_resolve_cli_wins_over_env`、`::test_resolve_env_fills_in_when_no_cli`、`::test_resolve_blank_env_falls_to_default`、`::test_resolve_invalid_env_warns_and_defaults`、`::test_resolve_invalid_cli_raises_value_error`、`::test_set_scene_invalid_raises`、`::test_set_scene_get_scene_roundtrip` |
| `scene_defaults(scene)` 返回稳定的每场景旋钮字典；`home=5s` / `office=15s` / `public=30s` / `audit=0s` presence gate；每场景都有非空 `llm_prior`；调用方用 `.get()` 防御性读取未来旋钮 | `test_scene.py::test_scene_defaults_home_presence_gate_is_5s`、`::test_scene_defaults_office_presence_gate_is_15s`、`::test_scene_defaults_public_presence_gate_is_30s`、`::test_scene_defaults_audit_presence_gate_is_zero`、`::test_scene_defaults_includes_llm_prior_for_every_scene`、`::test_scene_defaults_unknown_scene_raises`、`::test_callers_can_read_knobs_defensively` |
| `--scene SCENE` flag + `DITING_SCENE` env 接好；`--ble-presence-gate D` 覆盖场景默认；env 覆盖场景默认；空 / 非法 env 退到场景默认 | `test_cli.py::test_extract_scene_arg_parses_value`、`::test_extract_scene_arg_parses_equals_form`、`::test_extract_scene_arg_absent_returns_none`、`::test_extract_scene_arg_invalid_value_exits`、`::test_extract_scene_arg_missing_value_exits`、`::test_resolve_ble_presence_gate_uses_scene_default_when_no_cli_no_env`、`::test_resolve_ble_presence_gate_cli_overrides_scene_default`、`::test_resolve_ble_presence_gate_env_wins_over_scene_default`、`::test_resolve_ble_presence_gate_blank_env_falls_to_scene_default`、`::test_resolve_ble_presence_gate_invalid_env_falls_to_scene_default` |
| `classify_environment` 启发：Enterprise 认证 → office；≥ 30 BSSID → office；其他 → home；Enterprise 匹配大小写不敏感；阈值 30 含；security 为 None 时容错；开放 Wi-Fi 不自动判为 public | `test_scene.py::test_classify_wpa2_enterprise_returns_office`、`::test_classify_wpa3_enterprise_returns_office`、`::test_classify_case_insensitive_enterprise_match`、`::test_classify_dense_personal_network_is_office`、`::test_classify_sparse_personal_network_is_home`、`::test_classify_open_network_does_not_classify_as_public`、`::test_classify_null_security_falls_to_home`、`::test_classify_threshold_exactly_30_is_office`、`::test_classify_threshold_below_30_is_home`、`::test_classify_reason_is_human_readable` |
| `scenes.yaml` loader —— 缺文件 → 空；SSID 匹配；gateway_mac 匹配（大小写不敏感）；gateway_mac 优先于 SSID；非法 scene 名跳过 + 警告；缺匹配键跳过；顶层结构错误容错；YAML 解析错误容错；`DITING_SCENES_FILE` env 覆盖路径 | `test_scenes_config.py::test_missing_file_returns_empty_registry`、`::test_simple_ssid_match`、`::test_unknown_ssid_returns_none`、`::test_gateway_mac_match_case_insensitive`、`::test_gateway_mac_wins_over_ssid`、`::test_invalid_scene_name_in_entry_is_skipped`、`::test_entry_without_match_key_is_skipped`、`::test_malformed_top_level_is_tolerated`、`::test_unparseable_yaml_is_tolerated`、`::test_empty_file_is_empty_registry`、`::test_lookup_by_ssid_returns_none_for_blank`、`::test_env_var_overrides_default_path` |
| 启动 scene 解析：CLI / env 短路 yaml + 启发；yaml 命中给 source `yaml` + banner；启发在无 yaml 命中时触发；无 Wi-Fi 退到 `default` 不打 banner；`DITING_SCENE_QUIET=1` 静音 banner；banner 走 stderr 不走 stdout | `test_cli.py::test_resolve_scene_at_startup_cli_short_circuits_yaml_and_heuristic`、`::test_resolve_scene_at_startup_env_short_circuits_yaml_and_heuristic`、`::test_resolve_scene_at_startup_yaml_hit`、`::test_resolve_scene_at_startup_heuristic_when_no_yaml`、`::test_resolve_scene_at_startup_no_connection_falls_to_default`、`::test_emit_scene_banner_respects_quiet_env`、`::test_emit_scene_banner_writes_to_stderr_not_stdout`、`::test_emit_scene_banner_none_input_is_no_op` |

### `event-log`

| Requirement | 测试 |
|---|---|
| `session_meta` 在第一行；带 scene + scene_source + diting_version + ssid + gateway_ip + hostname；emit 幂等；disabled logger 是 no-op；SSID / gateway 允许 null 写入 | `test_event_log.py::test_session_meta_writes_header_with_all_fields`、`::test_session_meta_is_first_when_emitted_first`、`::test_session_meta_is_idempotent`、`::test_session_meta_disabled_logger_is_no_op`、`::test_session_meta_accepts_null_ssid_and_gateway` |
| **v1.7.1** —— `DitingApp.__init__` 和 `_run_monitor` 都在 emit `session_meta` 之前同步 `backend.get_connection()`，让 JSONL 头部带启动时的 SSID + 网关 IP，而不是 null。Backend 抛错（helper 未就绪、还没 Wi-Fi）时回退为 None | `test_tui_smoke.py::test_app_session_meta_carries_startup_ssid_and_gateway`、`::test_app_session_meta_absorbs_get_connection_failure` |
| `--log` 与 `diting monitor` 输出字节相等 | `test_event_log.py::test_to_path_writes_appendable_jsonl`、`::test_unicode_user_strings_survive_readable`（共享 writer 类） |
| 每个事件后强制 flush | `test_event_log.py::test_line_buffered_writes_are_visible_before_close` |
| atexit 钩子优雅关闭 writer | (gap — 没有专门的测试；行为在 `test_line_buffered_writes_are_visible_before_close` 里间接覆盖) |
| JSONL 键不随 UI 语言变 | `test_event_log.py::test_schema_keys_stay_english_under_zh_locale` |
| 时间戳本地时区 ISO-8601 带偏移 | `test_event_log.py::test_timestamps_are_iso_utc`、`::test_naive_datetime_treated_as_local_not_utc` |
| writer 接受 `None` 作 no-op | `test_event_log.py::test_disabled_logger_is_a_no_op` |
| `connection_update` 只进日志，不入 EventRing | `test_event_log.py::test_connection_update_emits_associated_on_first_poll`、`::test_connection_update_silent_when_first_poll_is_disassociated`、`::test_connection_update_emits_disassociate_on_drop`、`::test_connection_update_does_not_emit_on_bssid_to_bssid_change` |
| 七个新 emit 方法（`emit_ble_device_seen` / `emit_ble_device_left` / `emit_bonjour_service_seen` / `emit_bonjour_service_left` / `emit_lan_host_seen` / `emit_lan_host_left` / `emit_lan_host_dhcp_rotation`），每个 flush；no-op logger 全部吞掉 | `test_events.py::test_emit_ble_device_seen_writes_locale_stable_type`、`::test_emit_ble_device_left_includes_seen_for_seconds`、`::test_emit_bonjour_service_seen_writes_locale_stable_type`、`::test_emit_lan_host_dhcp_rotation_writes_previous_and_new_ip`、`::test_disabled_logger_swallows_all_seven_new_methods` |

### `events`

| Requirement | 测试 |
|---|---|
| 十二事件共享 schema 与 ring（从 5 扩到 12；新增 7 个 BLE / Bonjour / LAN 转移事件） | `test_event_log.py::test_emit_roam_includes_kind_when_supplied`、`::test_emit_latency_spike_carries_target_and_rtt`、`::test_emit_loss_burst_carries_lost_in_window`、`::test_emit_link_state_dataclass_passthrough`、`::test_emit_network_change_carries_router_ip_transition`；新增类型：`test_events.py::test_ble_device_seen_round_trip`、`::test_ble_device_left_round_trip`、`::test_bonjour_service_seen_round_trip`、`::test_bonjour_service_left_round_trip`、`::test_lan_host_seen_round_trip`、`::test_lan_host_left_round_trip`、`::test_lan_host_dhcp_rotation_round_trip` |
| **expand-event-ring** —— `EventRing` 默认容量 1000（原 100）；第 1001 个事件静默挤掉最旧的，`snapshot()` 保持最新在前；自定义 `capacity=` 入参仍然生效 | `test_events.py::test_ring_default_capacity_overflow_drops_oldest`、`::test_ring_custom_capacity_honored` |
| BLE 转移事件携带 rotation-folded 身份（identifier、name、vendor、service_categories）+ RSSI / `last_rssi_dbm` + 离开时 `seen_for_seconds` | `test_events.py::test_ble_device_seen_carries_identity`、`::test_ble_device_left_carries_seen_for_seconds` |
| **events-cascade-census-fold** —— BLE 转移事件额外携带 `device_type` / `device_class`（默认均为 None）；`BLEDeviceSeenEvent` 携带 `at_launch: bool`（默认 False），`BLEDeviceLeftEvent` 不带。JSONL：`device_type` / `device_class` 仅在非 None 时输出（Continuity type 落在 `device_type` 键下，绝不用 `type`）；`at_launch` 仅在 True 时输出；其余情况全部省略（保持旧日志形状稳定） | `test_events.py::test_ble_device_seen_carries_device_type_class_and_at_launch`、`::test_ble_device_left_carries_device_type_class`、`::test_emit_ble_device_seen_writes_device_type_class_at_launch`、`::test_emit_ble_device_seen_omits_device_type_when_none_and_at_launch_when_false`、`::test_emit_ble_device_left_writes_device_type_under_device_type_key` |
| Bonjour 转移事件携带 (service_type, name, host, category, vendor) + 出现时 addresses + 离开时 `seen_for_seconds` | `test_events.py::test_bonjour_service_seen_carries_addresses`、`::test_bonjour_service_left_carries_seen_for_seconds` |
| LAN 转移事件：seen / left / dhcp_rotation 带 MAC 身份；轮换事件带 previous_ip / new_ip | `test_events.py::test_lan_host_seen_carries_mac_identity`、`::test_lan_host_dhcp_rotation_carries_previous_and_new_ip`、`::test_lan_host_left_carries_last_reachable_ago` |
| 新事件 JSONL：None 字段省略；空 tuple 序列化为 `[]` | `test_events.py::test_new_events_omit_none_fields_from_jsonl`、`::test_new_events_serialise_empty_tuple_as_empty_list` |
| 每个事件是 frozen dataclass + timestamp | (compiler / dataclass 层强制；构造该事件的测试间接验证) |
| EventRing 有限大小、单线程 async | (gap — 没有 EventRing 限长的直接测试；ring 在产环境由 App 持有) |
| JSONL 用英文键 | `test_event_log.py::test_schema_keys_stay_english_under_zh_locale` |
| 时间戳本地 TZ ISO-8601 带偏移 | `test_event_log.py::test_timestamps_are_iso_utc`、`::test_naive_datetime_treated_as_local_not_utc` |
| `NetworkChangeEvent` 是控制信号，用户不可见 | `test_event_log.py::test_emit_network_change_carries_router_ip_transition`（writer 接受它）；不进 user-visible-ring 是 review-enforced |
| `RoamEvent` 新增 `previous_ssid` / `new_ssid`、`RFStirEvent` 新增 `ssid`，均默认 `None`（schema 兼容性追加） | `test_event_log.py::test_event_to_jsonl_roundtrip_roam_with_ssid_pair`、`::test_event_to_jsonl_roundtrip_rf_stir_with_ssid`、`::test_event_to_jsonl_omits_ssid_keys_when_none` |
| **add-familiarity-baseline** —— seen 事件（`ble_device_seen`、`bonjour_service_seen`、`lan_host_seen`）与 `roam` 新增可选 `familiarity` 字段（`first_time`/`occasional`/`habitual`/`returning`），仅在接入 store 时由 `EventLogger` 标注；否则 JSONL 省略该 key（旧形状兼容）。`BLEDeviceSeenEvent`/`BLEDeviceLeftEvent` 另带仅内存的 `vendor_id` / `manufacturer_hex`（familiarity key 的输入，永不序列化） | `test_event_log.py::test_ble_seen_omits_familiarity_without_a_store`、`::test_ble_seen_first_sighting_is_first_time`、`::test_lan_seen_carries_familiarity_keyed_on_mac`、`::test_bonjour_seen_carries_familiarity`、`::test_roam_carries_ap_familiarity_on_new_bssid` |
| **add-event-salience** —— 事件带可选 `salience` 层级（`noise`/`low`/`notable`/`high`），由 `EventLogger._emit` 从 scorer 集中标注；弃权类型省略（旧形状兼容）；桌面本地（companion wire 剥离） | `test_event_log.py::test_emit_stamps_salience_on_scored_event`、`::test_emit_omits_salience_on_unscored_event`（完整 scorer 覆盖见 `salience` 能力段） |
| **add-insight-events** / **forward-insights-over-companion** —— 新增 `insight` 事件类型，带稳定英文 `code`、`severity`（`info`/`note`/`warn`/`critical`）与**嵌套**的 `detail` 对象（缺省时省略；与 companion 线缆形状一致）；人类一行摘要在渲染时生成，不序列化 | `test_event_log.py::test_emit_insight_writes_code_severity_and_detail`、`::test_emit_insight_omits_detail_when_absent` |

### `familiarity-store`

| 需求 | 测试 |
|---|---|
| `familiarity_key` 为每类实体推导稳定、权威的身份 —— BLE 优先用厂商 payload（payload-fusion token），仅在无可用 payload 时退回 `(vendor_id, name)`，永不用滚动 UUID；排除 Apple Continuity payload（退回）；ap→`bssid`、lan→`mac`、bonjour→`service`；无稳定身份返回 `None` | `test_familiarity.py::test_ble_key_prefers_payload_not_uuid_or_name`、`::test_ble_key_falls_back_to_vendor_name_without_payload`、`::test_ble_apple_payload_is_not_used_as_key`、`::test_other_kinds_key_on_address_not_name`、`::test_key_is_none_without_stable_identity` |
| **extend-ble-familiarity-identity** —— BLE key 阶梯新增两级：payload 之后的 `ble:sd:<id>`（service-data 按设备 id，MiBeacon `FE95` MAC 经 `ble.service_data_identity` 在含-MAC 位置位时解析；无位/过短/他 schema/畸形则弃权）；以及最后兜底 `ble:vg:<vendor>`（权威归属但无按设备 token）。优先级 payload > sd > vn > vg；仅内存的 `service_data_id` 挂在 seen/left 事件上，left 停留时长折进同一 key | `test_ble.py::test_service_data_identity_extracts_mibeacon_mac`、`::test_service_data_identity_handles_full_128bit_uuid`、`::test_service_data_identity_abstains_without_mac_bit`、`::test_service_data_identity_abstains_on_short_frame`、`::test_service_data_identity_abstains_on_other_schema`、`::test_service_data_identity_never_raises_on_malformed`、`test_familiarity.py::test_ble_key_uses_service_data_id_when_no_payload`、`::test_ble_key_vendor_group_last_resort`、`::test_ble_key_precedence_payload_over_service_data`、`::test_ble_key_precedence_service_data_over_vendor_name_and_group`、`::test_ble_key_vendor_name_over_vendor_group`、`test_event_log.py::test_service_data_device_gets_sd_familiarity_and_dwell_folds`、`::test_vendor_only_device_gets_vendor_group_familiarity` |
| `observe_seen` 在并入本次出现之前按历史分类：首次→`first_time`；`>= _HABITUAL_DAYS`（3）个不同日→`habitual`；曾 habitual 但缺席 `> _RETURNING_GAP_DAYS`（7）→`returning`；否则 `occasional` | `test_familiarity.py::test_first_ever_is_first_time`、`::test_second_sighting_same_day_is_occasional`、`::test_habitual_after_three_distinct_days`、`::test_returning_after_long_absence` |
| `observe_left` 把 seen→left 停留时长折进每实体 EWMA（`0.3·新 + 0.7·旧`）；首样本作种 | `test_familiarity.py::test_dwell_ewma_folds` |
| store 跨重启持久化（记录、days 集合、dwell 往返）；读取 fail-soft（文件损坏→空，记录损坏→跳过，绝不抛错） | `test_familiarity.py::test_persistence_round_trip`、`::test_corrupt_file_is_failsoft`、`::test_corrupt_record_skipped_valid_kept` |
| 有界：flush 时淘汰 `> _AGE_OUT_DAYS`（30）未见的实体；上限 `_MAX_ENTITIES`，保留最近所见 | `test_familiarity.py::test_age_out_on_flush` |
| **fix-familiarity-tz-mismatch** —— store 容忍任意 naive/aware 时间戳混合而绝不抛错，在边界把 naive 规范化为本地时间：混合时区的 observe 经 flush 不崩且持久化为 aware；已持久化的 naive `last_seen` 在加载时自愈（classify + prune 不抛错）；分类运算跨混合时区保持正确（naive 的 habitual 出现 → aware 的 `returning` 判定） | `test_familiarity.py::test_mixed_naive_aware_observe_survives_flush`、`::test_persisted_naive_record_heals_on_load`、`::test_classify_across_naive_aware_mix` |
| BLE seen/left 构造时标注 `vendor_id` + `manufacturer_hex`（cluster-left 用 cluster 锚而非被淘汰成员，使 dwell 折进 seen 的 key）；left 侧 dwell 落到同一 payload key | `test_event_log.py::test_ble_familiarity_keys_on_payload_not_rotating_id`、`::test_ble_left_folds_dwell_under_payload_key` |
| 即使日志关闭基线也持续累积（store 在 sink 守卫之前更新） | `test_event_log.py::test_baseline_accrues_even_when_logging_disabled` |
| **fix-core-bugs-oui-cache-and-i18n** —— `familiarity_key("ble", ...)` 要求 `ble:vn:` 具备非空 `name`，对匿名 Apple Continuity 广播（`vendor_id == 0x004C`、无 `name`、无 `service_data_id`）返回 `None` 避免全部折叠成 `ble:vn:76/`；`_aware()` 统一转本地时区使 UTC 与本地时间戳落入同一本地自然日 | `test_familiarity.py::test_ble_apple_anonymous_returns_none`、`::test_utc_and_local_sightings_share_local_calendar_day` |

### `salience`

| 需求 | 测试 |
|---|---|
| 层级有序 `noise` < `low` < `notable` < `high`；未知/缺失层级排在 `noise` 之下；`meets_threshold` 比较正确，缺失层级不满足任何阈值 | `test_salience.py::test_tier_rank_is_ordered`、`::test_unknown_or_missing_tier_ranks_below_noise`、`::test_meets_threshold` |
| 到达事件按熟悉度加权：`habitual`→`noise`、`occasional`→`low`、`returning`→`notable`、`first_time`→`notable`（仅近距 BLE 设备 `rssi_dbm >= -60` 提升到 `high`）；无熟悉度→`low`（绝不 `noise`）；启动预热封顶在 `notable` 之下 | `test_salience.py::test_habitual_arrival_is_noise`、`::test_occasional_arrival_is_low`、`::test_returning_arrival_is_notable`、`::test_first_time_arrival_is_notable_when_far`、`::test_first_time_close_ble_is_high`、`::test_close_bump_is_ble_only`、`::test_absent_familiarity_arrival_is_low_never_noise`、`::test_at_launch_caps_below_notable` |
| 固有异常与熟悉度无关：`loss_burst`→`high`、`latency_spike`/`network_change`→`notable`、`rf_stir` 随 confidence 缩放（high/medium/low）、`link_state` disassociated→`notable` / associated→`low` | `test_salience.py::test_loss_burst_is_high`、`::test_latency_spike_is_notable`、`::test_network_change_is_notable`、`::test_rf_stir_scales_with_confidence`、`::test_link_state_disassociated_is_notable_associated_low` |
| `roam`：`band_switch`→`low`（常规换频）；跨 AP 按 payload 上的 AP 熟悉度排序 | `test_salience.py::test_band_switch_roam_is_low`、`::test_inter_ap_roam_to_new_bssid_is_notable` |
| 离开（`*_left`）→`noise`、`lan_host_dhcp_rotation`→`low`；`session_meta` / 未知类型 / 畸形输入弃权（`None`），绝不抛错 | `test_salience.py::test_departures_are_noise`、`::test_dhcp_rotation_is_low`、`::test_session_meta_abstains`、`::test_unknown_type_abstains`、`::test_never_raises_on_malformed` |
| `EventLogger._emit` 集中标注 `salience`（在 `familiarity` 之后、为 JSONL writer 与 observer tap 各算一次）；弃权类型省略该 key；标注反映同次 emit 的熟悉度 | `test_event_log.py::test_emit_stamps_salience_on_scored_event`、`::test_emit_omits_salience_on_unscored_event`、`::test_first_time_ble_seen_salience_reflects_familiarity` |
| `insight` 的 salience 由 severity 映射：`warn`/`critical`→`high`、`note`→`notable`、`info`→`noise`（故默认推送下限丢弃 info） | `test_event_log.py::test_emit_insight_writes_code_severity_and_detail`、`::test_warn_insight_salience_is_high`、`test_salience.py::test_critical_insight_is_high` |

### `insights`

| 需求 | 测试 |
|---|---|
| 引擎把 enriched payload 折入有界滚动窗口；hermetic（注入 payload + `now`）；忽略自身 `insight` 输出；畸形不抛错；旧事件淘汰 | `test_insights.py::test_ignores_insight_payloads`、`::test_never_raises_on_malformed`、`::test_loss_burst_with_unparseable_pct_does_not_raise`、`::test_old_events_pruned` |
| **2b** `new_device_cluster` —— 簇窗内 ≥ cluster-min 个 `first_time` 到达（跨 BLE/LAN/Bonjour）触发 `note`；habitual / 不足阈值 / 超窗不触发 | `test_insights.py::test_cluster_fires_on_three_first_time_arrivals`、`::test_cluster_spans_device_kinds`、`::test_habitual_arrivals_do_not_cluster`、`::test_two_arrivals_below_threshold_do_not_cluster`、`::test_arrivals_outside_cluster_window_excluded` |
| **tighten-new-device-cluster** —— BLE 到达仅在近距（RSSI ≥ `_CLUSTER_NEAR_RSSI_DBM` -70）才计入簇，排除无 RSSI 的 BLE（消除远场churn 的过度触发）；LAN/Bonjour 无距离维度，始终计入 | `test_insights.py::test_far_ble_arrivals_do_not_cluster`、`::test_ble_arrivals_without_rssi_do_not_cluster`、`::test_near_ble_arrivals_cluster`、`::test_lan_bonjour_arrivals_count_without_rssi` |
| 按 code 冷却：一窗内只触发一次，冷却过后有新证据再触发 | `test_insights.py::test_cooldown_fires_once_per_window` |
| **2c** live 化的 analyze 启发式：`repeated_disassociates`（≥3→warn）、`loss_observed`（→warn，峰值）、`latency_without_loss`（有延迟无丢包→note；有丢包则抑制）、`band_steering`（≥5 漫游、>70% 频段→info；跨 AP 不触发） | `test_insights.py::test_repeated_disassociates_warns`、`::test_two_disassociates_below_threshold`、`::test_loss_observed_warns_with_peak`、`::test_latency_without_loss_is_a_note`、`::test_latency_with_loss_suppresses_jitter_note`、`::test_band_steering_info`、`::test_mostly_inter_ap_roams_do_not_band_steer` |
| `format_insight_summary` 由 `code` + `detail` 本地化，未知 code 回退为 code 本身（EN↔ZH 在 `i18n.py` 同步） | `test_insights.py::test_format_summary_localised_keys`、`test_tui_helpers.py::test_event_format_line_insight_renders_summary`、`::test_event_format_line_insight_warn_uses_summary_for_loss` |
| TUI：引擎作为 logger observer 接入；collect 定时器把触发的 insight 落到 Events ring（并 emit + notify）；渲染 `[INSIGHT]` 行 | `test_tui_smoke.py::test_insight_engine_wired_and_drains_into_ring`、`test_tui_helpers.py::test_event_format_line_insight_renders_summary` |
| **forward-insights-over-companion** —— insight/威胁现在跨 companion 线缆转发，按 salience 把门（`info`→`noise` 丢弃；`note`/`warn`/`critical` 转发）；静默窗口按 insight `code` 计键；sink 以 v2 封装、剥离本地字段，门铃摘要为本地化一行 | `test_companion_sender.py::test_policy_forwards_insight_salience_gated`、`::test_policy_insight_silence_window_keyed_per_code`、`::test_sink_forwards_and_seals_insight_as_v2` |
| 多 observer logger：每个已注册 observer 都收到每条 payload；`set_observer` 管自己的槽位而不丢弃 `add_observer` 的 tap（引擎在 companion 重新配对后仍存活） | `test_event_log.py::test_multiple_observers_all_receive_payload`、`::test_set_observer_leaves_added_observers_intact` |
| **add-threat-detections** —— `critical` 严重级高于 `warn`：salience `high`、渲染为 `[THREAT]` 行、始终通知 | `test_salience.py::test_critical_insight_is_high`、`test_watchdog.py::test_maybe_notify_fires_for_critical_threat`、`test_tui_helpers.py::test_event_format_line_critical_insight_renders_threat_row` |

### `threats`

| 需求 | 测试 |
|---|---|
| 威胁引擎把 enriched 流折入有界状态；hermetic（注入 payload + `now`）；忽略自身 `insight` 输出；畸形不抛错；按 (code, target) 冷却 | `test_threats.py::test_ignores_insight_payloads`、`::test_never_raises_on_malformed`、`::test_evil_twin_cooldown_suppresses_repeat` |
| `evil_twin` —— 用户落到同一 SSID 但本会话此前未见过的 OUI 厂商的 AP 时触发；首个厂商 / 同厂商 / 未知(None)厂商不触发；按厂商 + BSSID 计，绝不把 SSID 当信任锚；不同 SSID 各自去抖 | `test_threats.py::test_evil_twin_fires_on_same_ssid_different_vendor`、`::test_evil_twin_first_vendor_does_not_fire`、`::test_evil_twin_same_vendor_does_not_fire`、`::test_evil_twin_via_roam_new_vendor`、`::test_evil_twin_none_vendor_cannot_fire`、`::test_evil_twin_distinct_ssids_independent_cooldown` |
| `deauth_storm` —— 紧窗内断连突增（≥ storm-min）触发 `critical`；缓慢 / 不足阈值不触发（缓慢由 `repeated_disassociates` 洞察覆盖）；从 `link_state` 推断，非 802.11 帧 | `test_threats.py::test_deauth_storm_fires_on_tight_burst`、`::test_deauth_storm_does_not_fire_when_spread_out`、`::test_deauth_storm_below_threshold_does_not_fire` |
| `follows_you` —— 陌生（`first_time`/`occasional`）BLE 标识跨 ≥2 个地点纪元（`network_change` 推进纪元）触发 `critical`；单纪元与 habitual 设备不触发 | `test_threats.py::test_follows_you_fires_across_network_change`、`::test_follows_you_single_epoch_does_not_fire`、`::test_follows_you_habitual_device_does_not_fire` |
| TUI：威胁引擎作为 logger observer 接入，与洞察引擎同在 collect 定时器中被抽取；触发的威胁以 `[THREAT]` 行落到 Events ring | `test_tui_smoke.py::test_threat_engine_wired_and_drains_into_ring` |
| **add-security-downgrade-threat** —— SSID 以弱于本会话最强密码的加密重连时 `security_downgrade` 触发 `critical`（open<WEP<WPA<WPA2<WPA3；过渡型取最强）；首次关联设基线（不触发）、同等或更强不触发、不可分级跳过、按 SSID 冷却。密码以桌面本地 `security` 字段挂在 associated `link_state` 上（进 JSONL，剥离出线缆） | `test_threats.py::test_security_downgrade_fires_on_weaker_cipher`、`::test_security_downgrade_first_association_does_not_fire`、`::test_security_downgrade_same_or_stronger_does_not_fire`、`::test_security_downgrade_baseline_is_strongest_seen`、`::test_security_downgrade_skips_unrankable_cipher`、`::test_security_downgrade_transitional_ranks_strongest`、`::test_security_downgrade_cooldown_per_ssid`、`test_event_log.py::test_associated_link_state_carries_security`、`test_companion_sender.py::test_sink_strips_familiarity_before_sealing`（现也含 `security`） |

### `i18n`

| Requirement | 测试 |
|---|---|
| 启动时一次性解析语言 | `test_i18n.py::test_detect_explicit_diting_lang_wins_over_locale`、`::test_detect_zh_from_lang_env`、`::test_detect_zh_from_lc_all_overrides_lang`、`::test_detect_falls_back_to_english`、`::test_detect_ignores_invalid_diting_lang_value`、`::test_resolve_cli_override_wins_over_env`、`::test_resolve_no_override_uses_env`、`::test_resolve_rejects_unknown_cli_value`、`::test_set_lang_rejects_unknown_value` |
| 用户字串走 `t()` | `test_i18n.py::test_t_returns_english_when_lang_is_english`、`::test_t_falls_back_to_english_when_zh_key_missing`、`::test_t_substitutes_placeholders`、`::test_t_substitutes_in_english_too`（`t()` 行为）；"无硬编码字串"覆盖是 review-enforced |
| 列对齐 widget 用 `pad_cells` / `fit_cells` | `test_i18n.py::test_pad_cells_pads_ascii_to_target_width`、`::test_pad_cells_treats_cjk_as_two_cells_each`、`::test_pad_cells_returns_unchanged_if_already_wide`、`::test_pad_cells_handles_mixed_ascii_and_cjk`（注：`fit_cells` 本身没有专门测试 — gap） |
| ZH UI 的 JSONL 键依然英文 | `test_event_log.py::test_schema_keys_stay_english_under_zh_locale` |
| 缩写（SSID/BSSID/RSSI 等）不译 | (review-enforced — 目录约定) |
| 目录里 `{placeholder}` 同步保留 | (review-enforced — 缺失会在渲染时 KeyError) |
| **v1.7.2** —— ZH 目录补齐 2026-05-25 中文版审计发现的七处文案缺口：Shift-P / 公共场景帮助行完整翻译；`service` 排序标记译为「服务」；`Noise / SNR` 标题译为「Noise / 信噪比」；裸 `" ago"` key 保留前导空格（`8s 前`）；Apple Continuity 协议名（Apple Companion / Apple Proximity）保留品牌字面而不半译；BLE 详情广告间隔提示改为值后置（「广告间隔约 1772 ms」） | `test_i18n.py::test_zh_catalog_has_lan_probe_help_string`、`::test_zh_catalog_translates_service_sort_token`、`::test_zh_catalog_translates_noise_snr_heading`、`::test_zh_catalog_preserves_leading_space_on_ago_key`、`::test_zh_catalog_keeps_apple_companion_brand_verbatim`、`::test_zh_catalog_keeps_apple_proximity_brand_verbatim`、`::test_zh_catalog_reorders_between_ads_hint_value_last` |
| **events-cascade-census-fold** —— ZH 目录提供启动点名汇总字符串（`session start` → `会话开始`、`{n} devices already present` → `已在场 {n} 个设备`、`enter to expand` → `回车展开`、`enter to collapse` → `回车收起`），保留 `{n}` 占位符 | `test_i18n.py::test_zh_catalog_has_census_summary_strings`、`::test_zh_catalog_preserves_placeholder_in_devices_present` |
| **fix-core-bugs-oui-cache-and-i18n** —— 补齐 `tui.py` 全部 21 处缺失 ZH 词条，并将 AST 守卫扩展至 `src/diting/` 全包所有模块 | `test_i18n.py::test_all_src_diting_t_strings_are_translated_in_zh` |

### `inventory`

| Requirement | 测试 |
|---|---|
| 4 步 AP 归属链 | `test_network.py::test_radio_overrides_win_over_rule_match`、`::test_radio_overrides_case_insensitive`、`::test_resolve_primary_rule`、`::test_resolve_secondary_rule_cross_oui`、`::test_resolve_three_aps_in_one_oui_do_not_collapse`、`::test_resolve_outside_window_returns_none`、`::test_cluster_label_groups_chip`（fallback） |
| `aps.yaml` 可选，缺失工具仍能跑 | `test_network.py::test_load_inventory_missing_file_returns_empty` |
| Inventory 同时承载 Wi-Fi OUI 厂商表 | `test_network.py::test_lookup_ap_vendor_known_oui_returns_name`、`::test_lookup_ap_vendor_unknown_oui_returns_none`、`::test_lookup_ap_vendor_invalid_input_returns_none`、`::test_lookup_ap_vendor_accepts_custom_map`、`::test_load_wifi_ouis_ships_full_ieee_registry`、`test_ble.py::test_load_ouis_ships_apple_magic_keyboard_oui` |
| Cluster label 跨会话稳定 | `test_network.py::test_cluster_label_groups_chip`、`::test_cluster_label_separates_unrelated`、`::test_cluster_label_none_or_malformed` |
| BSSID 格式归一（小写、冒号分隔） | `test_network.py::test_format_bssid_known_with_band`、`::test_format_bssid_unknown_passthrough`、`::test_format_bssid_none`、`test_ble.py::test_lookup_oui_vendor_dash_separated_mac`、`::test_lookup_oui_vendor_colon_separated_mac` |

### `installation`

| Requirement | 测试 |
|---|---|
| 一行 installer 在 macOS 上落地可用的 `diting`，无需 Python / uv / Xcode | （人工 — 在干净账号上端到端安装；下面单测覆盖 install.sh 各分支） |
| 在非 macOS 主机上拒绝并给出明确错误 | `test_install.py::test_install_script_refuses_linux`、`::test_install_script_refuses_unknown_uname` |
| Tarball SHA256 对 `SHASUMS256.txt` 校验，不一致即 abort | `test_install.py::test_install_script_aborts_on_sha_mismatch`、`::test_install_script_accepts_matching_sha` |
| Tarball 解压到 `~/.local/share/diting/`，symlink 落 `~/.local/bin/diting`；不要求 sudo | `test_install.py::test_install_script_lays_out_user_local_paths_in_dry_run` |
| Helper bundle 拷贝到 `~/Library/Application Support/diting/`，剥离 quarantine xattr | `test_install.py::test_install_script_primes_application_support_helper_in_dry_run` |
| **installer-permission-setup** —— 安装经 `diting setup` 驱动并验证 TCC（取代 fire-and-forget `open`）：TESTONLY 输出 `would run diting setup` 标记；`DITING_LANG` + `-AppleLanguages '(<tag>)'` 透传（locale 来自 `defaults read -g AppleLanguages`），使 helper UI 与 macOS 弹窗语言一致；非 TTY 安装保持非阻塞 | `test_install.py::test_install_script_primes_application_support_helper_in_dry_run` |
| `~/.local/bin` 不在 PATH 时输出对应 shell 的 PATH 更新提示（zsh / bash / fish 三种） | `test_install.py::test_install_script_emits_zsh_path_hint`、`::test_install_script_silent_when_already_on_path` |
| `DITING_VERSION=vX.Y.Z` 环境变量锁版本 | `test_install.py::test_install_script_uses_diting_version_override` |
| 冻结二进制与 `uv run diting` 开发流共存 | （review-enforced — 搜索路径优先级把 in-repo 开发构建排在前；通过 `test_helper.py::test_find_helper_repo_dev_build_shadows_application_support` 验证） |
| **fix-frozen-companion-crypto** —— 冻结构建强制收集懒导入的原生依赖（PyNaCl / cffi / `_cffi_backend`）、全部懒分发 `diting` 子模块（`--collect-submodules diting`）及懒加载三方依赖（`yaml`、`segno`），使懒加载子命令与 companion 屏（`k`）/ `companion status` 不再崩 `ModuleNotFoundError`；PyInstaller 命令保留这些收集 flag | `test_build_frozen.py::test_frozen_cmd_collects_pynacl_and_cffi_backend`、`::test_frozen_cmd_keeps_core_collects`（完整冻结构建 + `companion status` 冒烟为发布时/人工） |
| **v1.8.0** —— 三层输出梯度：TIER LOG（非 TTY）与改造前字节相同，保证 Homebrew + CI 解析继续可用；TIER PLAIN（TTY + `NO_COLOR` / `LC_ALL=C` / `TERM=dumb`）保留六步编号结构 + ASCII `[OK]` / `[FAIL]` 标记；TIER FULL（TTY + UTF-8 + 彩色）追加像素野兽 header + 24-bit ANSI 品牌橙 + Unicode `✓` / `✗` 标记 + 缩进 `Installed.` 收尾块。`DITING_INSTALL_FORMAT={full,plain,log}` 显式覆盖 | `test_install.py::test_tier_log_byte_identical_under_non_tty`、`::test_tier_full_under_pty`、`::test_tier_plain_under_pty_with_no_color`、`::test_tier_format_env_override_forces_log_on_tty`、`::test_tier_plain_under_lc_all_c`、`::test_die_with_marker_failure_path_keeps_exit_status` |
| **v1.8.0** —— CDN 回退下载梯度：`auto`（默认）先用 `curl --max-time 20` 试 GitHub，失败时回退到 `https://ghproxy.com/<github-url>`；`github` 锁回退（与改造前一致）；`ghproxy` 跳过 GitHub 直接走镜像（适合 CN 已知不通的用户）；`DITING_INSTALL_MIRROR` 取非法值时下载前即 abort。SHA256 校验对实际下载到的字节做，信任仍锚定 canonical SHASUMS（与哪条 URL 服务了字节无关） | `test_install.py::test_mirror_env_default_auto_ladder`、`::test_mirror_env_invalid_value_aborts`、`::test_mirror_env_github_only_skips_ghproxy_path`、`::test_mirror_env_ghproxy_keyword_uses_chain`、`::test_auto_ladder_falls_back_when_github_fails`、`::test_auto_ladder_emits_no_notice_when_github_succeeds`、`::test_sha_verification_runs_against_ghproxy_served_bytes`、`::test_completion_notice_uses_zh_locale_when_helper_lang_is_zh` |
| **install-mirror-resilience** —— 死掉的单一 `ghproxy.com` 回退换成有序的活代理链（`ghfast.top` → `gh-proxy.com` → `ghproxy.net`），每次尝试都做内容校验：`SHASUMS256.txt` 只有能解析出目标 tarball 的 64 位 hex 条目才接受（HTML/空的 200 一律拒绝），tarball 必须是合法 gzip 才接受；被拒的内容丢弃并试下一个；整条链都失败时报真实错误（不再是 "missing entry"）。`SHASUMS256.txt` 始终优先 GitHub 直连，与 tarball 来源无关。`DITING_INSTALL_MIRROR` 额外接受自定义 `http(s)://` 代理前缀；`ghproxy` 现在表示走活代理链（跳过 GitHub 优先）；非法值 abort 并提示 `auto\|github\|ghproxy\|<url>` | `test_install.py::test_mirror_chain_falls_through_to_second_proxy`、`::test_mirror_rejects_html_200_and_tries_next`、`::test_mirror_chain_exhausted_aborts`、`::test_shasums_prefers_github_direct_when_tarball_mirrored`、`::test_mirror_custom_url_override`、`::test_mirror_env_ghproxy_keyword_uses_chain`、`::test_mirror_env_invalid_value_aborts`、`::test_sha_verification_runs_against_ghproxy_served_bytes` |
| **harden-version-resolve** —— 最新版本解析同样走镜像：先试 `api.github.com`（带超时），失败后沿同一条候选链跟随 `releases/latest` 重定向，从最终 URL 的 `/tag/<version>` 解析 tag，且只接受版本号形状的值；全部失败时 abort 并同时点名 `DITING_VERSION` 与 `DITING_INSTALL_MIRROR` 两条出路。README（中英文）补充了 raw.githubusercontent.com 被拦时用代理前缀拉取 `install.sh` 本身的写法 | `test_install.py::test_version_resolve_falls_back_to_redirect_when_api_fails`、`::test_version_resolve_rejects_non_version_redirect`、`::test_version_resolve_failure_names_both_escapes` |
| **installer-permissions-step** —— 框架渲染（FULL / PLAIN）现在是七个编号步骤，TCC 授权成为独立的最后一步 `[7/7] Permissions`（用 `step_open` 头部，无自动 ✓，框住 `diting setup` 缩进后的正文）；`STEP_TOTAL` 驱动每个 `[n/N]`；标签列宽加到 11 使 `Permissions` 对齐 | `test_install.py::test_tier_full_under_pty`（断言 `[1/7]`/`[6/7]`/`[7/7]`/`Permissions`）、`::test_tier_plain_under_pty_with_no_color`、`::test_tier_plain_under_lc_all_c` |

### `lan-inventory`

| Requirement | 测试 |
|---|---|
| 能力默认开启；`LANInventoryPoller` 在用户首次进入 LAN 视图时延迟构造 | `test_lan.py::test_poller_not_constructed_before_lan_view_entry`、`::test_poller_constructed_on_first_lan_view_entry`；TUI 接线：`test_tui_smoke.py::test_lan_poller_lazy_starts_on_third_n_press` |
| 子网推导：netmask 比 /24 宽时，默认 cap 到 `iface_ip` 周围的 /24 | `test_lan.py::test_subnet_from_ifconfig_parses_typical_home_24`、`::test_subnet_caps_at_24_when_netmask_wider`、`::test_subnet_uses_full_subnet_when_netmask_is_25_or_narrower` |
| `DITING_LAN_INVENTORY_WIDE=1` 把 cap 放宽到 /22（仍强制） | `test_lan.py::test_subnet_caps_at_22_when_wide_flag_set`、`::test_subnet_still_caps_at_22_when_wide_flag_set_and_netmask_is_16`、`::test_subnet_uses_full_subnet_when_native_22_and_wide_flag_set` |
| ICMP sweep — 非特权 `ping -c 1 -W <ms>`，30 并发 `asyncio.Semaphore` | `test_lan.py::test_ping_one_returns_rtt_on_zero_exit`、`::test_ping_one_returns_none_rtt_on_nonzero_exit`、`::test_sweep_caps_concurrency_at_thirty` |
| `_ping_one` 解析 `time=X.XXX ms` 返回 `(reachable, rtt_ms \| None)`；stdout 解析不出时 `(True, None)`；非零退出 `(False, None)` | `test_lan.py::test_ping_one_returns_rtt_on_zero_exit`、`::test_ping_one_returns_none_rtt_on_nonzero_exit`、`::test_ping_one_returns_true_none_when_stdout_unparseable` |
| `_sweep` 返回 `{ip: (reachable, rtt_ms)}` 字典 | `test_lan.py::test_sweep_returns_per_ip_results_dict` |
| `arp -an` 解析提取 MAC ↔ IP 三元组；`<incomplete>` 行跳过 | `test_lan.py::test_arp_parse_extracts_mac_and_ip`、`::test_arp_parse_skips_incomplete_entries`、`::test_arp_parse_handles_mixed_format_lines` |
| `LANHost` 以小写 MAC 为 key；DHCP IP 轮转时 `first_seen` 保留 | `test_lan.py::test_lan_host_keyed_by_mac_keeps_first_seen_across_ip_change`、`::test_lan_host_last_seen_updates_on_every_observation` |
| `LANHost.last_rtt_ms` 由 sweep 填充；静默 tick 中保留 | `test_lan.py::test_lan_host_last_rtt_ms_populated_from_sweep`、`::test_lan_host_last_rtt_ms_preserved_when_silent_tick` |
| `LANHost.last_reachable_at` 与 `last_seen` 区分；主机静默时保留 | `test_lan.py::test_lan_host_last_reachable_at_set_on_successful_ping`、`::test_lan_host_last_reachable_at_preserved_when_silent`、`::test_lan_host_last_reachable_at_none_when_never_reached` |
| OUI refresh 脚本按 `registry` 参数解析三个 IEEE 层级（MA-L / MA-M / MA-S）| `test_lan.py::test_oui_refresh_script_parses_csv_to_aabbcc_keys`、`::test_oui_refresh_script_parses_each_tier_separately`、`::test_oui_refresh_script_dedupes_repeated_assignments` |
| 本地管理（随机）MAC 通过首字节 0x02 位标记 | `test_lan.py::test_is_randomised_mac_detects_locally_administered_bit`、`::test_is_randomised_mac_clears_for_universal_macs` |
| OUI 厂商查询走多层级注册表（MA-L 24-bit → MA-M 28-bit → MA-S 36-bit）；最长前缀胜出 | `test_oui_multitier.py::test_lookup_prefers_ma_s_over_ma_m_and_ma_l`、`::test_lookup_falls_back_to_ma_m_when_ma_s_missing`、`::test_lookup_falls_back_to_ma_l_when_higher_tiers_missing`、`::test_lookup_returns_none_when_no_tier_matches`、`::test_load_ouis_layered_tolerates_missing_files` |
| 单层级签名 `lookup_oui_vendor(mac, ouis)` 向后兼容 | `test_oui_multitier.py::test_legacy_signature_still_works`；`test_ble.py::test_lookup_oui_vendor_dash_separated_mac`、`::test_lookup_oui_vendor_colon_separated_mac`（未触动） |
| `LANHost.vendor` 是规范化显示名；`LANHost.vendor_raw` 保留 IEEE 原文；随机 MAC 两者均为 None | `test_lan.py::test_vendor_normalized_on_host_when_lookup_hits`、`::test_vendor_raw_preserved_when_normalization_changes_name`、`::test_vendor_raw_none_for_random_mac` |
| `_normalize_vendor` 剥离尾部公司形态噪声词（CO., LTD, CORPORATION, INC, TECHNOLOGIES 等） | `test_vendor_normalize.py::test_strips_co_ltd_suffix`、`::test_strips_corporation_suffix`、`::test_strips_technologies_suffix`、`::test_strips_inc_suffix` |
| `_normalize_vendor` 剥离开头的中国城市前缀（SHENZHEN、HANGZHOU、BEIJING、SHANGHAI、GUANGZHOU 等） | `test_vendor_normalize.py::test_strips_shenzhen_prefix`、`::test_strips_hangzhou_prefix`、`::test_strips_multiple_geographic_prefixes` |
| `_normalize_vendor` titlecase 输出，同时按 `_ACRONYM_OVERRIDES` 保留缩写（HP、IBM、ASUS、H3C、TP-Link 等） | `test_vendor_normalize.py::test_titlecases_default`、`::test_preserves_h3c_acronym`、`::test_preserves_asus_acronym`、`::test_preserves_tp_link_brand` |
| `_normalize_vendor` 在 16 cell 列宽处截断并加省略号 | `test_vendor_normalize.py::test_truncates_to_column_width`、`::test_idempotent_under_repeated_calls` |
| LAN 详情模态在 normalization 改了名字时，在 dim 续行展示 IEEE 原文 | `test_tui_helpers.py::test_lan_detail_shows_raw_ieee_continuation_when_normalized`、`::test_lan_detail_omits_raw_continuation_when_unchanged` |
| Bonjour 交叉引用走 `BonjourPoller._state` 填充 `bonjour_name` / `bonjour_services` | `test_lan.py::test_bonjour_cross_ref_pulls_name_from_state`、`::test_bonjour_cross_ref_aggregates_categories`、`::test_bonjour_cross_ref_leaves_name_none_when_no_match` |
| Poller 不开 raw socket、不做 TCP port scan / banner grab | (review-enforced — `src/diting/lan.py` 和 `src/diting/lan_probes.py` 可 grep 检查) |
| 主动探测层按 scene 默认开关：`home` / `office` / `audit` 默认开；`public` 默认关；`DITING_LAN_PROBE=0\|1` 覆盖 | `test_scene.py::test_scene_defaults_lan_active_probe_home_office_audit_true`、`::test_scene_defaults_lan_active_probe_public_false`；`test_lan_probes.py::test_resolve_lan_active_probe_env_overrides_scene_default`、`::test_resolve_lan_active_probe_env_blank_falls_through`、`::test_resolve_lan_active_probe_env_invalid_falls_through` |
| `DITING_LAN_UPNP_FETCH=0\|1` 控制 LOCATION HTTP GET 的可选拉取；默认开 | `test_lan_probes.py::test_resolve_upnp_fetch_enabled_default_true`、`::test_resolve_upnp_fetch_enabled_env_zero_disables` |
| NBNS Name Query：RFC 1002 50 字节通配符 `*` 包（NBSTAT 0x0021 / IN）| `test_lan_probes.py::test_encode_nbns_status_query_is_50_bytes`、`::test_encode_nbns_status_query_uses_wildcard_name_and_nbstat_type`、`::test_encode_nbns_status_query_uses_txn_id`、`::test_encode_nbns_status_query_rejects_out_of_range_txn_id` |
| NBNS Status Response 解析：提取名字表；挑选 workstation（suffix `0x00`、unique） | `test_lan_probes.py::test_parse_nbns_returns_name_table`、`::test_parse_nbns_workstation_name_picks_zero_suffix_unique`、`::test_parse_nbns_skips_group_names`、`::test_parse_nbns_truncated_data_returns_empty`、`::test_parse_nbns_malformed_data_does_not_raise` |
| SSDP M-SEARCH 包结构：HTTP/1.1、`ssdp:all`、MX 可配置 | `test_lan_probes.py::test_ssdp_msearch_packet_has_required_headers`、`::test_ssdp_msearch_packet_can_set_mx` |
| SSDP 响应解析：提取 SERVER / LOCATION / USN / ST | `test_lan_probes.py::test_parse_ssdp_extracts_server_location_usn_st`、`::test_parse_ssdp_rejects_non_200_response`、`::test_parse_ssdp_ignores_malformed_payload`、`::test_parse_ssdp_picks_source_ip_from_caller` |
| UPnP LOCATION XML 解析：提取 friendlyName + modelName；对外部实体免疫 | `test_lan_probes.py::test_parse_upnp_xml_extracts_friendly_name_and_model_name`、`::test_parse_upnp_xml_returns_none_on_missing_fields`、`::test_parse_upnp_xml_ignores_external_entity_doctype` |
| **harden-security-privacy-and-state-dir** —— UPnP LOCATION 拉取拦截非 HTTP（`file://`）、域名、回环、链路本地/云元数据（`169.254.169.254`）、公网 IP、与 `expected_ip` 不匹配、HTTP 30x 重定向以及 XML `<!DOCTYPE`/`<!ENTITY` 实体放大；`LANInventoryPoller` 用信号量限制 UPnP 并发并传入来源 IP；NBNS 解析遵循 RFC 1002 `QDCOUNT=0` 与 `QDCOUNT=1`，校验 QR/NBSTAT/`RDLENGTH`，`_nbns_one` 校验 `txn_id` 与源 IP | `test_lan_probes.py::test_validate_upnp_url_rejects_unsafe_targets`、`::test_validate_upnp_url_enforces_expected_ip`、`::test_fetch_upnp_location_blocks_redirects`、`::test_parse_upnp_xml_rejects_internal_entity_expansion`、`::test_parse_nbns_rfc1002_qdcount_zero`、`::test_parse_nbns_rejects_wrong_txn_id`、`::test_nbns_one_rejects_spoofed_source_ip_and_txn_id`、`test_lan.py::test_ssdp_phase_passes_expected_ip_and_bounds_concurrency` |
| 主动探测 phase fail-soft（NBNS / SSDP / mDNS-meta 异常永不向外抛） | `test_lan.py::test_run_active_probes_swallows_nbns_exception`、`::test_run_active_probes_swallows_ssdp_exception`、`::test_run_active_probes_returns_normally_on_total_phase_failure` |
| `LANHost` 新增 `nbns_name` / `upnp_server` / `upnp_friendly_name` / `upnp_model`；通过 `_apply_probe_results` 按 IP 合并 | `test_lan.py::test_apply_probe_results_merges_nbns_into_state`、`::test_apply_probe_results_merges_upnp_into_state`、`::test_apply_probe_results_leaves_untouched_hosts_alone`、`::test_apply_probe_results_preserves_prior_enrichment_when_new_value_none` |
| Public scene 一次性 consent override：`_one_shot_probe_armed=True` 跑一次后清零 | `test_lan.py::test_one_shot_probe_armed_runs_probes_once_then_clears`、`::test_one_shot_probe_armed_clears_even_when_no_host_replied` |
| BonjourPoller 暴露 `send_meta_query()` 发一条 PTR 查询 `_services._dns-sd._udp.local.`（RFC 6763 §9） | `test_mdns.py::test_send_meta_query_returns_false_when_zeroconf_not_started`、`::test_send_meta_query_returns_true_when_zeroconf_running` |
| **fix-core-bugs-oui-cache-and-i18n** —— OUI（`wifi_ouis*.json`，与 BLE 共用，移除重复的 `bluetooth_ouis*.json`）、GATT 服务表与 member-UUID 表按 `(path, mtime_ns, size)` 做进程内缓存 | `test_network.py::test_load_wifi_ouis_caches_by_file_stat`、`test_ble.py::test_load_ouis_and_uuid_tables_cache_by_stat` |
| `_ping_one` 在 RTT 之外解析 TTL；返回 `(reachable, rtt_ms, ttl)` 三元组 | `test_lan.py::test_ping_one_returns_rtt_on_zero_exit`、`::test_ping_one_returns_true_none_when_stdout_unparseable`、`::test_ping_one_returns_false_none_on_oserror`、`::test_ping_one_returns_none_rtt_on_nonzero_exit` |
| `ttl_class_for(ttl)` 把 TTL 分桶：`unix`（50-64）/ `windows`（100-128）/ `router`（200-255）/ None | `test_lan.py::test_ttl_class_unix_band`、`::test_ttl_class_windows_band`、`::test_ttl_class_router_band`、`::test_ttl_class_out_of_range_returns_none`、`::test_ttl_class_none_input_returns_none`、`::test_ttl_class_decremented_hop_still_unix` |
| `LANHost.ttl` + `LANHost.ttl_class` 由 sweep 结果填充；静默 tick 中保留 | `test_lan.py::test_lan_host_ttl_populated_from_sweep`、`::test_lan_host_ttl_preserved_when_silent_tick`、`::test_lan_host_ttl_class_derived_from_ttl_value` |
| `_unpack_sweep_entry` 兼容 2 元组和 3 元组的 sweep_results 形状 | `test_lan.py::test_unpack_sweep_entry_handles_three_tuple`、`::test_unpack_sweep_entry_handles_legacy_two_tuple`、`::test_unpack_sweep_entry_handles_none` |
| 设备分类器：gateway 永远 router；AirPrint Bonjour → printer；UPnP SmartTV/Hisense/Samsung → tv；Hikvision/Dahua/Tapo/Imou → camera；Tuya/Xiaomi/Aqara → smart-home；Sonos/Bose/JBL → speaker；Synology/QNAP → nas；Apple Companion → phone；Nintendo/Sony Interactive → gaming；TP-Link/H3C/Asus/Ubiquiti → router；Windows TTL fallback → desktop | `test_device_class.py::test_gateway_wins_router_regardless_of_vendor`、`::test_airprint_bonjour_signals_printer`、`::test_printer_vendor_signals_printer`、`::test_upnp_smarttv_header_signals_tv`、`::test_hisense_vendor_signals_tv`、`::test_airplay_bonjour_signals_tv`、`::test_hikvision_vendor_signals_camera`、`::test_upnp_camera_server_header_signals_camera`、`::test_tuya_vendor_signals_smart_home`、`::test_xiaomi_vendor_signals_smart_home`、`::test_sonos_bonjour_signals_speaker`、`::test_bose_vendor_signals_speaker`、`::test_synology_vendor_signals_nas`、`::test_smb_bonjour_signals_nas`、`::test_apple_companion_signals_phone`、`::test_nintendo_vendor_signals_gaming`、`::test_tp_link_vendor_signals_router`、`::test_h3c_vendor_signals_router`、`::test_windows_ttl_signals_desktop`、`::test_no_signals_returns_none`、`::test_classifier_never_raises_on_minimal_host` |
| 分类器是纯函数 —— 无 I/O、无全局状态、对任何字段组合都不抛 | `test_device_class.py::test_classifier_with_predicate_raising_skips_and_continues`、`::test_classifier_never_raises_on_minimal_host` |
| `_merge_arp_into_state` 在每个 LANHost 上填 `device_class`；`_apply_probe_results` 在探测富集后重新分类 | `test_lan.py::test_merge_populates_device_class_when_classifier_matches`、`::test_apply_probe_results_reclassifies_after_upnp_lands` |
| LAN 详情模态：`device_class` 非空时渲染 `Class:` 行；空时省略 | `test_tui_helpers.py::test_lan_detail_shows_class_row_when_device_class_present`、`::test_lan_detail_omits_class_row_when_device_class_none` |
| LAN 详情模态：ttl 非空时渲染 `<值> (<class>)`；空时省略 | `test_tui_helpers.py::test_lan_detail_shows_ttl_row_with_class`、`::test_lan_detail_shows_ttl_row_without_class`、`::test_lan_detail_omits_ttl_row_when_ttl_none` |
| `LANActiveProbeConsentedEvent` 数据类带 `timestamp / scene / ssid / nbns_packets / ssdp_packets / mdns_packets`；`EventLogger.emit_lan_active_probe_consented` 写出一条带稳定类型名的 JSONL；ssid 为 None 时省略；sink 为 None 时是无操作 | `test_events.py::test_lan_active_probe_consented_dataclass_carries_required_fields`、`::test_lan_active_probe_consented_logger_writes_jsonl`、`::test_lan_active_probe_consented_omits_ssid_when_none`、`::test_lan_active_probe_consented_logger_with_none_path_is_noop` |
| LAN 行布局（Phase 4 / Fing UX）：`[new]` chip + class 列出现在 vendor **左侧**；device_class 为 None 时 class 列空填；first_seen ≥ 24h、self、gateway 时不带 chip | `test_tui_helpers.py::test_lan_row_includes_class_column_when_device_class_set`、`::test_lan_row_class_column_blank_when_device_class_none`、`::test_lan_row_new_chip_present_when_first_seen_within_24h`、`::test_lan_row_new_chip_absent_when_first_seen_outside_24h`、`::test_lan_row_new_chip_absent_for_self`、`::test_lan_row_new_chip_absent_for_gateway`、`::test_lan_header_line_includes_class_column_before_vendor` |
| `LANProbeConsentScreen` 列出 NBNS 137 / SSDP 1900 / mDNS 5353 包 + 后果说明；SSID 为 None 时显示 `(disassociated)`；冷却中 footer 显示 `wait 2s`，过后翻为 `y probe now`；冷却中按 `y` 是静默 no-op | `test_tui_helpers.py::test_lan_probe_consent_modal_body_lists_packets_and_consequences`、`::test_lan_probe_consent_modal_renders_disassociated_when_ssid_none`、`::test_lan_probe_consent_modal_footer_shows_wait_during_cooldown`、`::test_lan_probe_consent_action_confirm_is_silent_during_cooldown` |
| OUI 查询能处理 macOS `arp -an` 去掉前导零的 octet 形式（`24:f:9b:29:c:56` → 24:0f:9b 前缀）| `test_oui_multitier.py::test_lookup_handles_stripped_zero_octets_in_first_three`、`::test_lookup_legacy_signature_also_handles_stripped_zero_octets`、`::test_lookup_rejects_malformed_octet_count`、`::test_lookup_rejects_oversize_octets` |
| **v1.7.2** —— `_read_arp_cache` 在采集时即对每个 octet 做零位补齐，保证下游所有消费方（LAN 列表、详情弹窗、JSONL 转场事件）都拿到标准的 `aa:bb:cc:dd:ee:ff` 形式，与 macOS `arp -an` 是否裁剪前导零无关；对已经补齐的输入是幂等的 | `test_lan.py::test_arp_parse_zero_pads_stripped_octets`、`::test_arp_parse_idempotent_on_already_padded_mac`、`::test_arp_parse_lowercases_upper_input`、`::test_canon_mac_handles_all_zero_octets` |
| `_read_arp_cache` 过滤掉 IPv4 / IPv6 组播目的 MAC（`01:00:5e:*`、`33:33:*`）—— 这些是 SSDP / mDNS 发送时的副产物，不是真实主机 | `test_lan.py::test_arp_parse_filters_ipv4_multicast_destination_macs`、`::test_arp_parse_filters_ipv6_multicast_destination_macs`、`::test_is_multicast_dest_mac_unit` |
| 事件面板显示本机时间而非 UTC；UTC-aware 事件时间戳通过 `.astimezone()` 转换，与 JSONL `_iso` 约定一致 | `test_tui_helpers.py::test_event_ts_renders_local_time_for_utc_aware_event`、`::test_event_ts_handles_naive_datetime` |
| 分类器：HomePod（`AirPlay audio` + `HomeKit`）→ speaker；iPad（`AirPlay` + `Apple Companion`，无 `AirPlay audio`）→ phone；Apple TV（仅 AirPlay）→ tv；**带 AirPlay receiver 的 Mac（`AirPlay audio` 无 `HomeKit`、厂商=Apple）→ laptop，绝非 speaker**。**针匹配 mdns 模块在 LANHost 上存的人类可读类别字符串（`AirPlay`、`AirPlay audio`、`Apple Companion`、`HomeKit`、`Sonos`、`Mac`、`Screen sharing` 等），不是原始 service-type 名（`_raop._tcp`、`_companion-link._tcp` 在 `bonjour_services` 里永远不会出现）。** | `test_device_class.py::test_homepod_airplay_audio_plus_homekit_signals_speaker_not_tv`、`::test_homepod_full_apple_signature_signals_speaker_not_phone`、`::test_mac_with_airplay_receiver_enabled_signals_laptop_not_speaker`、`::test_ipad_airplay_plus_companion_signals_phone_not_tv`、`::test_apple_tv_airplay_alone_still_signals_tv` |
| Bonjour TXT 里的 Apple 型号代码（`Mac14,2`、`AudioAccessory6,1`、`iPhone16,1`、`iPad14,3`、`AppleTV14,1`）通过 `_APPLE_MODEL_PREFIXES` 映射到设备类。最高置信度的 Apple 侧信号 —— 优先于规则表；解决 Bonjour 类别区分不开 Mac vs HomePod 的根本难题。iPad 路由到专属的 `tablet` 类（不是 phone）| `test_device_class.py::test_apple_model_mac_signals_laptop`、`::test_apple_model_audioaccessory_signals_speaker`、`::test_apple_model_iphone_signals_phone`、`::test_apple_model_ipad_signals_tablet_not_phone`、`::test_apple_model_appletv_signals_tv`、`::test_apple_model_unknown_prefix_falls_through`、`::test_apple_model_macbookpro_explicit_prefix_wins` |
| 设备名（Bonjour 名、反向 DNS hostname）**故意不参与**分类。两个字段都由用户控制 —— 改名不应该改变设备分类。仅使用权威信号：vendor OUI、Bonjour TXT model code、scene 门控的探测结果 | `test_device_class.py::test_bonjour_name_ipad_pattern_does_NOT_signal_tablet`、`::test_renamed_homepod_to_macbook_still_classifies_correctly`、`::test_apple_model_code_still_wins_over_misleading_name` |
| `_bonjour_extract_apple_model` 遍历 Apple Continuity TXT 键（`_airplay._tcp` 用 `model`，`_companion-link._tcp` 用 `rpMd`，`_raop._tcp` 用 `am`），第一个非空胜出。随机 MAC 的 iPad 即使只发 Apple Companion，也能通过 companion-link TXT 里的 `rpMd=iPad14,3` 分类为 tablet，无需依赖可被欺骗的 Bonjour 名 | `test_lan.py::test_bonjour_cross_ref_pulls_apple_model_code_from_txt`、`::test_bonjour_cross_ref_pulls_apple_model_code_from_rpmd_txt`、`::test_bonjour_cross_ref_pulls_apple_model_code_from_am_txt`、`::test_bonjour_cross_ref_apple_model_none_when_no_txt_key_present` |
| `_build_bonjour_index` 返回 `(host, services, apple_model)` 三元组；`LANHost.bonjour_model` 携带同一 IP 上任一 Bonjour entry 的 `model=` TXT 值 | `test_lan.py::test_bonjour_cross_ref_pulls_apple_model_code_from_txt`、`::test_bonjour_cross_ref_apple_model_none_when_no_txt_key_present` |
| LAN 详情模态 Identity Model 行优先用 `bonjour_model` 而非 UPnP；通过 `_APPLE_MODELS` 查表渲染为 `<友好名> (<原始代码>)`（例如 `MacBook Air 13-inch (M2, 2022) (Mac14,2)`）；未知代码原文展示 | `test_tui_helpers.py::test_lan_detail_identity_prefers_bonjour_model_with_friendly_name`、`::test_lan_detail_identity_uses_raw_code_when_apple_model_unknown` |
| Bonjour 行 vendor 为 None 时，回退到 LAN 侧 OUI 厂商（按 IP 在 `_lan_index_by_ip()` 中匹配），dim cyan 显示标记"借自 LAN" | (review-enforced — `_bonjour_borrow_vendor` in `tui.py`，由 `_bonjour_row_line` 和 `_bonjour_by_host_rows` 调用) |
| Bonjour 详情模态新增 `LAN host` 交叉引用段：MAC、OUI 厂商、设备分类、TTL、NBNS、UPnP server / friendly / model —— 与 LAN 详情模态的 Bonjour services 段对称 | (review-enforced — `BonjourDetailScreen._section_lan_cross_ref` in `tui.py`，无 LAN 主机匹配时省略) |
| LAN 详情模态：网关行的 TTL 不再加 (class) 括号（国内路由器 TTL=128 标 "windows" 误导）；非网关行仍保留括号 | `test_tui_helpers.py::test_lan_detail_ttl_row_suppresses_class_for_gateway`、`::test_lan_detail_ttl_row_keeps_class_for_non_gateway` |
| LAN 详情模态：探测后显示 Active discovery 段（NBNS / UPnP server / friendly name / model）；未探测时显示 `(not probed)`；Identity Model 行从 `upnp_model` 回退到 `upnp_friendly_name` | `test_tui_helpers.py::test_lan_detail_shows_active_discovery_section_with_nbns`、`::test_lan_detail_shows_active_discovery_placeholder_when_nothing_probed`、`::test_lan_detail_identity_shows_model_when_upnp_model_set`、`::test_lan_detail_identity_falls_back_to_friendly_name_when_no_model`、`::test_lan_detail_identity_omits_model_when_neither_field_set` |
| `[new]` chip 灰度期：`first_seen` 落在 LAN poller `_constructed_at` 的 `_NEW_CHIP_GRACE_S` 窗口内时不触发 chip（初始 sweep 基线，不是真新）；之后加入的主机正常触发 | `test_tui_helpers.py::test_lan_row_new_chip_suppressed_for_initial_sweep_with_anchor`、`::test_lan_row_new_chip_still_fires_after_grace_with_anchor`、`::test_lan_row_new_chip_falls_back_to_old_behavior_without_anchor` |
| `LANInventoryUpdate` 每 tick 发射；`r` 触发 `force_now()` 立即扫描 | `test_lan.py::test_force_now_schedules_immediate_sweep`、`::test_update_carries_cap_prefix_and_subnet_capped_flags` |
| `LANInventoryPoller` 对新增非本机非网关 MAC 发 `LANHostSeenEvent`；同 MAC 换 IP 时在 merge 前发 `LANHostDHCPRotationEvent`；静默超过 `_HOST_LEFT_TIMEOUT_S` 时发 `LANHostLeftEvent`；本机 + 网关绝不发 seen | `test_lan.py::test_poller_emits_seen_on_new_non_self_non_gateway_mac`、`::test_poller_skips_seen_for_self_and_gateway`、`::test_poller_emits_dhcp_rotation_before_ip_update`、`::test_poller_emits_left_after_host_left_timeout`、`::test_poller_does_not_re_emit_seen_for_known_mac` |

### `link-health`

| Requirement | 测试 |
|---|---|
| 网关 ICMP，WAN 走 TCP/53 | `test_latency.py::test_ping_once_records_rtt`、`::test_parse_ping_time_ms_decimal`、`::test_parse_ping_time_ms_integer`（ICMP）；`::test_tcp_probe_records_rtt_on_successful_connect`、`::test_tcp_probe_loss_on_timeout`、`::test_tcp_probe_loss_on_connection_refused`（TCP） |
| 60s 滚动窗口、单调时钟剪枝 | `test_latency.py::test_aggregate_yields_median_loss_and_jitter`、`::test_aggregate_window_actually_drops_old_samples`、`::test_aggregate_loss_pct_in_zero_to_hundred_range`、`::test_aggregate_empty_returns_none_fields` |
| 网络切换 → probe 重置 | (gap — `NetworkChangeEvent` 已透出；reset 行为通过 DNS-refresh 测试 `test_dns_refresh_runs_on_cadence` 间接观察) |
| Loss-burst + latency-spike 事件 | `test_latency.py::test_detect_latency_spike_requires_both_thresholds`、`::test_detect_loss_burst_three_of_last_five`、`::test_detect_loss_burst_one_loss_does_not_fire`、`::test_record_returns_stamped_sample_matching_detect_latency_spike` |
| WAN-only 故障与全断区分 | `test_latency.py::test_wan_skipped_reason_dns_eq_gateway`、`::test_wan_skipped_reason_no_dns` |

### `macos-helper`

| Requirement | 测试 |
|---|---|
| Helper 是 `.app`，cdhash 锚 TCC 授权 | (人工 — bundle 构建路径；用户安装时验证) |
| **helper-gui-launch-on-cocoa-flags** —— 用 Cocoa 旗标打开 bundle（`open --args -AppleLanguages "(en)"`）会启动 GUI 权限窗口，而不是 `exit(64)`（这正是 `diting setup` 下“弹窗从未出现”的根因）；真正的拼写错误仍 exit 64；已知子命令不受影响 | （helper 侧；对重建后的 bundle 人工验证 —— `-AppleLanguages "(en)"` 进程存活 / 启动 GUI；`frobnicate` exit 64；`location-status` exit 4） |
| **fix-location-status-registration** —— `location-status` 通过 `CLLocationManager` 授权回调读取定位授权（而非在 manager 注册前同步读属性导致的虚假 notDetermined）—— 于是已授权的 bundle 不再被永远报成 “waiting”；仍不弹窗。`permission.probe` 并发跑三个探测 | （helper 侧：人工验证 —— 未决定 bundle 上 `location-status` 经回调/超时返回 exit 4，无弹窗、无挂起）；`test_setup.py::test_probe_prefers_readonly_when_supported`（探测形状不变） |
| **polish-setup-ux** —— helper 状态窗口顶部对齐（内容钉在 content view 顶部、按内容自适应大小 —— 不再左下角悬空），显示 diting 应用图标 + 标题 + 次要色说明 + 每个权限一行状态，每行带一个彩色 SF Symbol 字形（待处理灰圈 / 品牌橙进行中 / 绿色已授权 / 橙三角被拒）；`location-status` 支持 `DITING_LOC_SETTLE` | （helper 侧；人工验证重建后的 bundle —— 窗口顶部对齐、带图标与字形行；`DITING_LOC_SETTLE=0.5 location-status` 约 1 秒内返回） |
| **scan-never-prompts** —— `scan` 子命令绝不触发定位 TCC 弹窗：`ScanWorker` 通过委托回调读取已 settle 的授权（不弹窗），仅在已授权时注册并扫描；`notDetermined`/`denied`/`restricted` → 返回 redacted 扫描、不调用 `requestWhenInUseAuthorization`。修复了 `/tui-audit` 期间授权仍为 notDetermined（如刚重建的 cdhash）时每个轮询 tick 都弹一次定位弹窗的问题 | （helper 侧；在当前 notDetermined 机器上人工验证 —— `scan` 约 6 秒返回 redacted JSON，连续三次扫描零弹窗） |
| Helper 暴露离散子命令为唯一集成点 | `test_helper.py::test_has_ble_scan_subcommand_true_when_help_lists_it`、`::test_has_ble_scan_subcommand_false_for_pre_0_5_helper`、`::test_has_bluetooth_permission_true_on_zero_exit`、`::test_has_bluetooth_permission_false_on_unauthorized` |
| Wi-Fi 扫描 JSON 带显式 `schema` 整数 | `test_helper.py::test_scan_v2_returns_networks_and_iface_meta`、`::test_scan_v1_iface_string_yields_empty_meta`、`::test_scan_v3_parses_bss_load_and_station_count`、`::test_scan_v3_parses_802_11r_capability_flag` |
| BLE 扫描每条广播一行 JSON | `test_ble.py::test_malformed_line_skipped_subsequent_parsed`、`::test_mixed_stream_routes_each_line_to_correct_bucket` |
| 广播对象透传 CoreBluetooth 字段 | `test_ble.py::test_schema_4_raw_passthrough_fields_populate` |
| 已连接快照来自 IOBluetoothDevice（不是 CoreBluetooth） | `test_ble.py::test_connected_line_routes_to_connected_dict_only`、`::test_ble_scan_update_propagates_connected_through_poller` |
| Python 端可自动发现 helper | `test_helper.py::test_find_helper_env_override_wins`、`::test_find_helper_env_override_can_point_at_binary`、`::test_find_helper_returns_none_when_nothing_present`、`::test_bundle_path_extracts_app_dir`、`::test_bundle_path_none_for_loose_binary` |
| `find_helper()` 也能发现一行 installer 安装到 `~/Library/Application Support/diting/diting-tianer.app` 的 bundle；in-repo 开发构建优先级仍最高 | `test_helper.py::test_find_helper_picks_up_application_support_bundle`、`::test_find_helper_repo_dev_build_shadows_application_support` |
| TCC 拒绝时 helper exit 3 + stderr "bluetooth unauthorized" | `test_ble.py::test_permission_denied_via_subprocess_exit_code`、`test_helper.py::test_has_bluetooth_permission_false_on_unauthorized` |
| Helper bundle 用 diting logo 作为 AppIcon（Info.plist 声明 `CFBundleIconFile=AppIcon`，iconset 全套尺寸入库） | `test_helper.py::test_helper_bundle_declares_appicon_and_ships_iconset` |
| 安装期 helper 按定位 → 蓝牙 → 通知顺序请求权限（`HelperAppDelegate` 状态机） | （人工 — 构建后运行 `open helper/diting-tianer.app`，观察状态窗口上每次只显示一个 TCC 弹窗） |
| Helper 提供 `notify --title T --body B` 子命令，通过 `UNUserNotificationCenter` 以 bundle 身份发通知 | （人工 — `helper/diting-tianer.app/Contents/MacOS/diting-tianer notify --title test --body hi` 弹出带 diting logo 的横幅） |
| Helper 语言兜底走 `Bundle.preferredLocalizations.first`（不再走 `Locale.preferredLanguages.first`），与 macOS 挑 `.lproj` 的源头一致 | （review-enforced — `detectHelperLang` 的 Swift 代码） |
| `associate` 子命令：JSON 响应解析覆盖每一种 exit code / payload 组合（`ok=true`、`enterprise_unsupported`、`cancelled`、`auth_failed`、`ssid_not_found`、`unknown`），映射到 `AssociateResult` 数据类 | `test_helper_associate.py::test_associate_ok_zero_exit`、`::test_associate_ok_with_keychain_saved`、`::test_associate_enterprise_exits_5`、`::test_associate_cancelled_exits_6`、`::test_associate_auth_failed_exits_7`、`::test_associate_ssid_not_found_exits_8`、`::test_associate_malformed_json_falls_back_to_unknown`、`::test_associate_subprocess_oserror_returns_unknown`、`::test_associate_timeout_returns_unknown` |
| `associate` 拒绝 argv 上的 `--password`，exit 64（安全护栏）；密码只走 stdin | （人工 — Swift 端 `runAssociateAndExit` 的护栏；review-enforced） |
| `associate` 不调 `iface.disassociate()`，把 L2 断开窗口压到最小（沿用 `force_reroam` 的同一道理） | （review-enforced — Swift 中 `runAssociateAndExit` 仅调用 `associate(toNetwork:password:error:)`） |
| 无 Keychain 时弹原生 AppKit 密码 sheet；`NSSecureTextField` 由 helper bundle 渲染 | （人工 — `/tui-audit` 真机回归；首次加入网络场景） |
| 勾上"记住密码"后通过 `SecItemAdd` 把密码写到 login keychain 的 `com.chenchaoyi.diting.tianer` 服务命名空间，附 `SecAccessControlCreateWithFlags(..., .userPresence, ...)` ACL；回写失败不影响 join 本身成功 | （人工 — `/tui-audit` 真机回归；用 Keychain Access.app 验证条目的 Access Control 页要求 user-presence） |
| 读缓存路径：`SecItemCopyMatching` 在 diting 服务命名空间内查询发生在 `associate(...password:)` 之前；命中时直接调用 `associate(...password: <recovered>)`，**不再**对安全网络做一次 `associate(...password: nil)` 兜底 | （review-enforced — `WiFiAssociate.swift` 中 `proceed(net:iface:)` 与 `attemptKeychainRead` 的实现） |
| 不查 `kSecAttrService = "AirPort"`（System keychain）—— 这条路在 PR #75 已确认不可用（每次读都弹 admin 密码，没有指纹路径） | `grep '"AirPort"' helper/Sources/diting-tianer/WiFiAssociate.swift` 应只剩 `attemptKeychainWrite` 注释中说明"为什么不写到这里"的那一处 |
| 同一已保存 SSID 第二次按 `j` 时，弹的是 Touch ID / 登录密码框（**不是** admin 密码），通过认证后无感关联 | （人工 — `/tui-audit` 真机回归；首次加入、关闭并重开详情、再按 `j`） |
| 取消 Touch ID / 登录密码框时，helper 响应 JSON 携带 `keychain_read: "denied"`，缓存条目**不**被删除，流程跌落到 AppKit 密码 sheet | （人工 — `/tui-audit` 真机回归；取消系统弹框后观察密码 sheet 出现） |
| 缓存密码过期：associate 报 `auth_failed`，密码 sheet 弹出，重新提交时 `SecItemAdd` 返回 `errSecDuplicateItem`，`SecItemUpdate` 仅写 `kSecValueData`，保留原始 `.userPresence` ACL，下一次读仍只弹一次 Touch ID 而非重新授权 | （人工 — `/tui-audit` 真机回归；在 AP 处轮换密码后按 `j`；后续 join 应只弹一次 Touch ID） |
| `kSecUseOperationPrompt` 走 locale 派发（按 `LANG` / `LC_ALL` 决定 EN/ZH）；helper 侧文案为 `diting wants to join Wi-Fi "<SSID>"` / `diting 想要连接 Wi-Fi "<SSID>"` | （review-enforced — Swift 中 `keychainReadPrompt(ssid:)`；注意 macOS 部分版本可能仍按系统 locale 渲染对话框） |
| **oui-module-and-swift-helper-split** —— `diting.oui` 独立承担三层 OUI 加载与查询（`diting.ble` 保持 re-export 兼容）；Swift helper 的 `ble-scan` 移除重复 `BLEAdParser` 仅透传 Schema-4 原始字节，Python `ble.py` 通过 `detect_advertisement()` 统一分类 `type`/`device_class`（并兼容旧 Schema-3 载荷） | `test_oui_multitier.py::test_oui_module_exports_canonical_helpers`、`test_ble.py::test_raw_schema_4_helper_payload_classified_in_python`、`helper-build` CI（`swift build`） |

### `mdns-scanning`

| Requirement | 测试 |
|---|---|
| `BonjourPoller` 只订阅白名单内的服务类型，绝不订阅 meta 类型 | `test_mdns.py::test_service_category_known_type_returns_friendly_name`、`::test_service_category_unknown_type_returns_none`、`::test_poller_subscribes_only_to_curated_list` |
| `BonjourDevice` 携带广播解析后的所有字段（service_type、name、host、port、addresses、txt、vendor、category、first/last_seen） | `test_mdns.py::test_poller_emits_snapshot_after_first_announce`、`::test_txt_decode_drops_non_utf8_values` |
| 厂商解析走 5 步链（TXT vendor → OUI → 主机名模式 → 服务类型 hint → 放弃） | `test_mdns.py::test_resolve_vendor_txt_field_wins`、`::test_resolve_vendor_hostname_pattern_falls_through_to_apple`、`::test_resolve_vendor_service_hint_catches_chromecast`、`::test_resolve_vendor_all_steps_abstain_returns_none` |
| 状态表在 `remove_service` 回调时清理，并以 TTL 兜底 | `test_mdns.py::test_poller_removes_on_remove_service_callback`、`::test_poller_ttl_fallback_when_no_remove_observed` |
| 缓存活性保活：每次 tick 时，state 里那些 service-instance 名仍在 `zc.cache` 中存活（有任一未过期记录）的条目都会被刷新 `last_seen=now`，避免 HomePod 这种「info 不变 → 不触发 update_service → 60 s 后被 TTL 误删」的陷阱 | `test_mdns.py::test_poller_cache_refresh_bumps_last_seen_for_alive_entry`、`::test_poller_cache_refresh_skips_when_only_expired_records`、`::test_poller_cache_refresh_skips_when_no_records` |
| TTL 兜底默认值从 60 s 上调到 300 s | `test_mdns.py::test_poller_ttl_default_is_five_minutes` |
| 每 30 s 对每个 state 条目发起一次主动 re-probe（fire-and-forget），让那些 announce TTL < 300 s 的设备记录不会从 zeroconf 缓存里老化掉；任何卡住的 probe 不允许阻塞 snapshot 输出 | `test_mdns.py::test_poller_active_probe_scheduled_per_state_entry_at_cadence`、`::test_poller_active_probe_does_not_block_snapshot_yield`、`::test_poller_active_probe_default_cadence_is_thirty_seconds` |
| `BonjourPanel` 渲染 vendor / name / services / age / id 列（无 RSSI / 信号条 / connected 分割） | `test_tui_smoke.py::test_view_toggle_cycles_wifi_ble_mdns_lan_wifi`、`tui_snapshot.py`（explore 模式真机回归） |
| 诊断面板在 mDNS 视图下渲染 Bonjour 侧汇总 | `test_tui_smoke.py::test_view_toggle_cycles_wifi_ble_mdns_lan_wifi` |
| `BonjourPoller.stop()` 会清理 zeroconf 后台线程 | `test_mdns.py::test_poller_stop_joins_background_thread` |
| `BonjourDevice.vendor_trace` 记录解析链中生效的那一步（`txt-vendor` / `oui` / `hostname-pattern` / `service-type-hint`；abstain 时两者都是 None） | `test_mdns.py::test_resolve_vendor_with_trace_records_txt_step`、`::test_resolve_vendor_with_trace_records_oui_step`、`::test_resolve_vendor_with_trace_records_hostname_step`、`::test_resolve_vendor_with_trace_records_service_hint_step`、`::test_resolve_vendor_with_trace_abstain_returns_none_pair` |
| Bonjour 挂载即在 worker 线程（`asyncio.to_thread`）后台预热，按 `n` 切换到 BLE / mDNS 即时且幂等，绝不阻塞事件循环 | `test_tui_smoke.py::test_bonjour_prewarms_at_mount`、`::test_bonjour_view_switch_is_idempotent_after_mount_prewarm`、`test_mdns.py::test_start_browser_runs_on_worker_thread` |
| consumer 任务异常退出时会清掉 `_mdns_poller`，下一次按 `n` 能重建 | `test_tui_smoke.py::test_bonjour_consumer_task_resets_poller_on_unexpected_error` |
| `BonjourPoller` 在 `add_service`（及 cache-warmup race 的 `update_service`）发 `BonjourServiceSeenEvent`；在 `remove_service` 与 TTL backstop 都发 `BonjourServiceLeftEvent`；active probe 不会重发 seen | `test_mdns.py::test_poller_emits_seen_on_add_service`、`::test_poller_emits_left_on_remove_service`、`::test_poller_emits_left_on_ttl_backstop`、`::test_poller_active_probe_refresh_does_not_re_emit_seen` |
| `BonjourPanel` 支持 `by-host` 排序模式，把同一 host 的多个服务折叠成一列逗号串；`s` 在 `service` → `by-host` → `service` 之间循环 | `test_tui_helpers.py::test_bonjour_panel_by_host_mode_folds_services_alphabetically`、`::test_bonjour_panel_s_key_cycles_modes_in_app_state`、`::test_bonjour_panel_by_host_truncates_long_services_with_ellipsis`；`tui_snapshot.py::bonjour_by_host_mode`（回归） |
| mDNS "Top vendors" 诊断行的未知厂商桶渲染为 `(unknown) N`，不再写成 `? N` | `test_tui_helpers.py::test_mdns_diagnostics_top_vendors_uses_unknown_label` |

### `roam-detection`

| Requirement | 测试 |
|---|---|
| 0–100 链路评分附理由 | `test_tui_helpers.py::test_link_score_rewards_stronger_cleaner_candidate` |
| **fix-event-vendor-cap-zh-reason-punct** —— 漫游评分理由从句使用本地化标点：en 用 ASCII `( a, b )`，zh 用全角 `（a、b）` | `test_tui_helpers.py::test_reason_clause_ascii_in_en`、`::test_reason_clause_fullwidth_in_zh` |
| 同名 SSID 候选必须 ≥ +10 dB 才浮出 | `test_tui_helpers.py::test_best_same_ssid_candidate_requires_meaningful_delta` |
| 浮出的候选带评分 + 按 c 提示 | `test_tui_helpers.py::test_score_line_reports_better_same_ssid_candidate` |
| 按 c 切换 Wi-Fi 关再开 | (人工 — `force_reroam()` 是 backend 特定的) |
| `_health_line` 与 `_link_score` 词汇一致 | (review-enforced — 约定；这条要拦的 bug 之前出过一次) |
| `WiFiPoller` 在每次 BSSID 切换观察到的 `Connection.ssid` 上填出 `previous_ssid` / `new_ssid` | `test_poller.py::test_roam_event_fills_ssid_from_connection_updates` |

### `tui-shell`

| Requirement | 测试 |
|---|---|
| 四个垂直堆叠面板，固定顺序；第三槽四态轮转 wifi/ble/mdns/lan | `test_tui_smoke.py::test_app_boots_and_quits`（App composes；面板存在隐含验证）、`::test_view_toggle_cycles_wifi_ble_mdns_lan_wifi` |
| 第三槽面板 border_title 始终显示四视图标签页，详情内容移到 border_subtitle | `test_tui_helpers.py::test_view_tabs_border_title_lists_all_four_views`、`::test_view_display_name_maps_internal_tokens_to_user_names`；`test_tui_smoke.py::test_panel_border_title_carries_tab_indicator` |
| LAN 视图在首次 `LANInventoryUpdate` 落地前渲染 `(正在扫描子网…)` 占位行；落地后渲染行表 | `test_tui_helpers.py::test_lan_panel_renders_sweeping_placeholder_before_first_snapshot`、`::test_lan_panel_renders_rows_after_first_snapshot`；`tui_snapshot.py::lan_view`（regression-only） |
| LAN 面板把 `is_self` 用 `★` 钉到顶，然后 `is_gateway` 同样带 `★`，余下按 IP 升序 | `test_tui_helpers.py::test_lan_panel_renders_self_and_gateway_pinned_to_top`、`::test_lan_panel_sorts_remaining_rows_by_ip_ascending` |
| LAN 面板对本地管理 MAC 行标 `(随机 MAC)` 替代厂商 | `test_tui_helpers.py::test_lan_panel_marks_random_mac_with_label` |
| LAN Diagnostics 摘要行带 hosts / named / 厂商未知计数 + 子网（被截断时带 `· 截自 /N` 注解）+ `上次扫描` 相对时间 | `test_tui_helpers.py::test_lan_diagnostics_renders_full_summary_line`、`::test_lan_diagnostics_annotates_capped_subnet_when_netmask_wider`、`::test_lan_diagnostics_omits_capped_annotation_when_full_subnet_swept` |
| LANDetailScreen 模态渲染 Identity / Network / Bonjour services / Activity 段；关键 `Esc` / `i` / `q` | `test_tui_helpers.py::test_lan_detail_modal_renders_all_sections` |
| LANDetailScreen Network 段在 `last_rtt_ms` 已知时新增 Latency 行；未知时该行省略 | `test_tui_helpers.py::test_lan_detail_modal_renders_latency_row_when_rtt_known`、`::test_lan_detail_modal_omits_latency_row_when_rtt_unknown` |
| LANDetailScreen Network 段始终渲染 Reachable 行：`此次扫描` / 相对时间 / `从未` | `test_tui_helpers.py::test_lan_detail_modal_renders_reachable_row_this_sweep`、`::test_lan_detail_modal_renders_reachable_row_with_relative_time_when_older`、`::test_lan_detail_modal_renders_never_when_never_reachable` |
| LANDetailScreen Bonjour services 段始终渲染；为空时显示 `（无 Bonjour 服务）` 占位 | `test_tui_helpers.py::test_lan_detail_modal_renders_bonjour_empty_state_when_no_services`、`::test_lan_detail_modal_renders_bonjour_services_when_present` |
| EventsScreen 过滤循环改为八桶：`all` / `roam` / `rf_stir` / `latency` / `link_state` / `ble` / `bonjour` / `lan`（按键 `0`-`7`）；HelpScreen 列出全部八个 | `test_tui_helpers.py::test_events_screen_filter_cycle_has_eight_buckets`、`::test_events_screen_filter_keys_map_to_buckets_in_order`；HelpScreen 文本 review-enforced |
| **v1.7.2** —— EventsScreen 弹窗把连续的 `BLEDeviceSeenEvent`（`(vendor, name_label)` 元组相同）折叠为一行带 `×N` 的群组；`name_label` 先走轮换标识守卫，所以不同的临时标识可以被折叠到同一 `(rotating ID)` 群组；遇到非 BLE 事件 或 `(vendor, name_label)` 变化即终止当前群组；过滤桶在折叠之前生效；磁盘上的 JSONL 日志不受影响 | `test_tui_helpers.py::test_events_screen_collapses_three_consecutive_identical_ble_seens`、`::test_events_screen_does_not_collapse_across_vendor_change`、`::test_events_screen_non_ble_event_breaks_the_grouping_run`、`::test_events_screen_collapses_rotating_id_label_across_different_identifiers`、`::test_events_screen_grouped_row_renders_arrow_to_latest_timestamp`、`::test_events_screen_jsonl_log_untouched_by_modal_grouping`、`::test_events_screen_filter_then_group_order_is_filter_first` |
| EventsPanel 渲染七种新事件类型，前缀标签 `[BLE]` / `[BJ]` / `[LAN]` 与每种事件的格式 | `test_tui_helpers.py::test_events_panel_renders_ble_device_seen_line`、`::test_events_panel_renders_ble_device_left_line_with_duration`、`::test_events_panel_renders_bonjour_service_seen_line`、`::test_events_panel_renders_bonjour_service_left_line_with_duration`、`::test_events_panel_renders_lan_host_seen_line`、`::test_events_panel_renders_lan_host_left_line_with_duration`、`::test_events_panel_renders_lan_dhcp_rotation_line` |
| **events-cascade-census-fold** —— `[BLE]` seen/left 标签走 BLE 列表的 name 级联（共享 resolver：helper name → `(rotating ID)` → `device_type` → `device_class` → 占位符）；占位符仅在 vendor+name+device_type+device_class+service_categories 全空时为 `(anonymous)`（与 `is_silent_device` 一致），否则为 `(unknown)` | `test_tui_helpers.py::test_format_ble_seen_uses_helper_name`、`::test_format_ble_seen_falls_back_to_device_type`、`::test_format_ble_seen_falls_back_to_device_class`、`::test_format_ble_seen_unknown_when_vendor_only`、`::test_format_ble_seen_anonymous_only_when_truly_silent`、`::test_format_ble_left_uses_cascade` |
| **fix-core-bugs-oui-cache-and-i18n** —— 弹窗打开时 `DitingApp.check_action` 禁用主屏动作（含 `priority=True` 的 `up`/`down`/`enter`/`i`）避免劫持滚动或无限叠弹窗；`splash.py` Tier B 按显示宽度截断 CJK、Tier A 去除每步固定休眠 | `test_tui_smoke.py::test_modal_blocks_app_priority_keybindings`、`test_splash.py::test_tier_b_truncates_cjk_by_cell_width`、`::test_tier_a_does_not_sleep_between_steps` |
| **events-cascade-census-fold** —— EventsScreen 把每段连续的 `at_launch=True` BLE seen 折叠成一行可选中的汇总 `session start · N devices already present (vendor ×count …)`（top-3 厂商分布 + 溢出）；Enter/`→` 切换展开/收起（默认收起）；`at_launch=False` 的 seen、所有 left、非 BLE 事件照常逐条渲染；折叠遵守 `[5] BLE` 过滤；JSONL 日志不受影响 | `test_tui_helpers.py::test_events_screen_folds_at_launch_census_into_summary_row`、`::test_events_screen_census_summary_vendor_breakdown_top3`、`::test_events_screen_expand_collapse_census_summary`、`::test_events_screen_mid_session_seen_not_folded`、`::test_events_screen_census_fold_respects_ble_filter`、`::test_events_screen_census_single_device_not_folded` |
| Diagnostics 内容跟随激活视图 | `test_tui_smoke.py::test_toggle_view_swaps_third_panel`、`::test_view_toggle_cycles_wifi_ble_mdns_lan_wifi`、`::test_diagnostics_renders_link_line_when_latency_data_available` |
| 模态压栈、Esc/同字母关 | `test_tui_smoke.py::test_help_modal_question_mark_to_close`、`::test_help_modal_renders_through_pilot_query`、`::test_pressing_h_is_a_no_op`、`::test_events_modal_open_and_close`；`tui_snapshot.py::events_modal`、`::help_modal`、`::basics_modal`、`::ble_detail_decoded`（regression） |
| Footer 是单一 GroupedFooter 三段；Modals 段列出 `events` / `companion`（`k`）/ `help` / `basics` | (gap — 没有 footer 分组的单元测试；regression 捕获里可见) |
| **add-panel-zoom-and-scope-reroam** —— `z` 原地放大当前列表面板（活窗口部件，不是快照）；`z`/Esc 还原；放大状态跟随 `n` 切换视图；模态层打开时不生效 | `test_tui_smoke.py::test_zoom_maximizes_and_restores_active_panel`、`::test_zoom_follows_view_cycle`、`::test_zoom_inert_under_modal` |
| **add-panel-zoom-and-scope-reroam** —— `c` 重选 AP 仅限 Wi-Fi 视图：非 Wi-Fi 视图下 `check_action` 返回 False 且 footer 不显示该项；footer 在所有视图的 Scan/view 段显示 `z` 放大 | `test_tui_smoke.py::test_reroam_disabled_off_wifi_view`、`::test_footer_scopes_reroam_and_shows_zoom` |
| **add-listening-mark-empty-state** —— 等待态渲染谛听兽 listening mark：`_listening_mark(tick, caption)` 为纯函数（第 0 帧 = 静息无脉冲点；脉冲右移并循环；3 行兽形永不变化；caption 以 dim-italic 追加）；LAN 等待态显示 mark，首条主机行落地即清除；`app._paused` 时帧冻结 | `test_tui_helpers.py::test_listening_mark_frame0_is_rest`、`::test_listening_mark_pulse_travels_and_wraps`、`::test_listening_mark_beast_rows_constant`、`::test_listening_mark_caption_appended`、`test_tui_smoke.py::test_lan_waiting_state_shows_listening_mark`、`::test_lan_rows_clear_listening_mark` |
| 帮助 + 术语表模态记录合成的洞察/威胁层（帮助里的 `Insights & threats` 段；companion `k` 绑定；`--notify` 的 TUI 洞察/威胁路径；术语表 `Familiarity` / `INSIGHT` / `THREAT`）；中文渲染无英文 fall-through | `test_tui_smoke.py::test_help_modal_renders_through_pilot_query`（渲染不报错）；内容与 EN↔ZH parity 由 review 把关 |
| 隐藏 binding 为高级用户存在 | `test_tui_smoke.py::test_pause_and_resume`、`::test_force_rescan_does_not_crash`、`::test_cycle_sort_modes`（绑定能触发）；footer 不显示隐藏 binding 是 review-enforced |
| **fix-consumer-teardown-race** —— `_consumer_guard` 包住五个事件消费 worker：`NoMatches`（测试上下文关闭时面板已卸载、worker 还在 drain 队列——CI 上的 `NoMatches('#conn')` flake）让 worker 安静退出；其它异常原样向上抛 | `test_tui_smoke.py::test_consumer_guard_absorbs_nomatches`、`::test_consumer_guard_propagates_other_exceptions`、`::test_consumers_launch_wrapped_in_guard` |
| **polish-event-rendering** —— BLE 事件行的厂商经 `_BLE_VENDOR_DISPLAY` 别名映射渲染（列表/事件两个面一致：显示 `Huami` 而非 IEEE 注册全名）；无别名的原样通过；`(anonymous)` / `(unknown)` 回退不变。EventsScreen 按事件时间戳最新在前排序（稳定）——门控的首见时间戳不再交错；JSONL 与底部事件条保持发射顺序 | `test_tui_helpers.py::test_ble_event_vendor_label_applies_display_alias`、`::test_ble_event_vendor_label_passes_through_unaliased`、`::test_events_newest_first_sorts_interleaved_timestamps`、`::test_events_newest_first_stable_for_equal_timestamps` |
| **fix-event-vendor-cap-zh-reason-punct** —— 别名解析后事件厂商标签截到 `_BLE_EVENT_VENDOR_MAX` 格，仅截断并补 `…`（过长的无别名注册名不再整串渲染）；不超长的无别名厂商原样（无 `…`、无补白）；有别名的仍显示别名 | `test_tui_helpers.py::test_ble_event_vendor_caps_long_unaliased`、`::test_ble_event_vendor_short_unchanged`、`::test_ble_event_vendor_alias_still_applies` |
| **polish-event-rendering** —— `fit_cells(..., ellipsis=True)`：溢出时少截一格并补 `…`（精确等宽、绝不切开宽字形）；不溢出时与普通形式输出一致；BLE name/services 与 mDNS name/services 列启用 | `test_i18n.py::test_fit_cells_ellipsis_marks_truncation`、`::test_fit_cells_ellipsis_exact_width_with_cjk`、`::test_fit_cells_ellipsis_noop_when_fits` |
| Header 显示 title + 时钟；subtitle 反映实时状态 | `test_tui_smoke.py::test_brand_header_carries_live_title_and_subtitle` |
| 品牌雷达 mark（`docs/design/diting-design/assets/logo-mark.svg`）以 Unicode 半格字符在 header 中以品牌橙渲染 | `test_tui_smoke.py::test_brand_header_renders_logo_mark`；`tui_snapshot.py::wifi_main_en`（regression 捕获半格字符上 `fill: #fea62b` 的品牌橙样式） |
| App title 固定为 `diting v<版本>`（取自 importlib.metadata），运行版本号一眼可见 | `test_tui_smoke.py::test_app_title_carries_version` |
| Wi-Fi 事件行（漫游、RF 扰动）展示相关 SSID：previous_ssid == new_ssid 时单段 `SSID: <名>`；不同时 `SSID: <前> → <后>`；两侧均为 `None` 或 `""`（隐藏 SSID）时整段省略 | `test_tui_helpers.py::test_format_roam_event_includes_ssid_when_same_on_both_sides`、`::test_format_roam_event_renders_ssid_transition_when_different`、`::test_format_roam_event_omits_ssid_segment_when_both_none`、`::test_format_roam_event_omits_ssid_segment_for_hidden_ssid`、`::test_format_rf_stir_event_includes_ssid_when_present`、`::test_format_rf_stir_event_omits_ssid_segment_when_none` |
| 所有 list-style 视图面板共享同一套行选中 + 查看手势（`up` / `down`、`i` / `enter`、鼠标点击即查看；Esc / `i` / `q` 关 modal 不动选择）；如需偏离该手势必须改本 Requirement | `test_tui_smoke.py::test_wifi_inspect_opens_modal_on_first_press`、`::test_bonjour_inspect_opens_modal_on_first_press`（与既有的 BLE 覆盖 `tui_snapshot.py::ble_detail_decoded` 并列） |

### `wifi-detail-modal`

| Requirement | 测试 |
|---|---|
| Wi-Fi 行按 BSSID 选中；BSSID 被 TCC 屏蔽时回退到 `(ssid, channel)` 合成 key | `test_tui_smoke.py::test_wifi_selection_keyed_by_bssid_survives_resort`、`::test_wifi_selection_clears_when_target_drops_out`、`test_tui_helpers.py::test_scan_row_key_uses_bssid_when_available`、`::test_scan_row_key_falls_back_to_ssid_and_channel`、`::test_scan_row_key_handles_hidden_ssid` |
| 键盘 `up` / `down` / `enter` / `i` priority binding（Wi-Fi 视图外 no-op） | `test_tui_smoke.py::test_wifi_inspect_opens_modal_on_first_press` |
| 鼠标点击 → 一手选中+打开 modal | （人工；鼠标路径与键盘 `i` 共用 `_wifi_set_selected(inspect=True)` 入口） |
| Modal 渲染每个 `ScanResult` 字段，分成 Identity / Radio / Signal / Beacon IE / Activity 五段 | `test_tui_helpers.py::test_wifi_detail_renders_identity_radio_signal_activity_sections`、`::test_wifi_detail_renders_beacon_ie_when_present`、`::test_wifi_detail_omits_beacon_ie_when_all_fields_absent` |
| Signal history 段在 EnvironmentMonitor 有 ≥ 2 个 RSSI 样本时渲染 sparkline + σ 基线；否则省略 | `test_tui_helpers.py::test_wifi_detail_signal_history_omitted_when_no_env_monitor`、`::test_wifi_detail_signal_history_omitted_when_under_two_samples`、`::test_wifi_detail_signal_history_renders_sparkline_and_sigma` |
| Same physical AP 段通过 `NetworkInventory.is_same_ap` 列出同 AP 的兄弟无线电；只有自身一个 BSSID 时省略 | `test_tui_helpers.py::test_wifi_detail_siblings_omitted_when_singleton`、`::test_wifi_detail_siblings_renders_when_inv_groups_radios` |
| Roam history 段按 BSSID 过滤事件环，按时间倒序最多 10 条；无匹配事件时省略 | `test_tui_helpers.py::test_wifi_detail_roam_history_omitted_when_ring_empty`、`::test_wifi_detail_roam_history_renders_matching_events_newest_first` |
| Recommendation 段仅在被查看的行就是当前关联 BSSID 且 `_best_same_ssid_candidate` 找到更强候选时渲染 | `test_tui_helpers.py::test_wifi_detail_recommendation_omitted_when_not_associated`、`::test_wifi_detail_recommendation_renders_for_associated_row_with_better_candidate`、`::test_wifi_detail_recommendation_omitted_when_no_clearly_better` |
| BSSID 被 TCC 屏蔽时给出可读 hint 而不是静默 | `test_tui_helpers.py::test_wifi_detail_redacted_bssid_renders_tcc_hint_and_omits_vendor` |
| AP 名只来自 `aps.yaml`；无匹配时不出现 | `test_tui_helpers.py::test_wifi_detail_renders_ap_name_when_inventory_matches`、`::test_wifi_detail_omits_ap_name_row_when_inventory_misses` |
| Esc / `i` / `q` 关闭 modal 不动选择 | （review-enforced；binding 是声明式的） |
| detail modal 上 `j` 键打开 `JoinConfirmScreen`；binding 在 footer 文案中体现 | `test_tui_smoke.py::test_wifi_detail_j_opens_join_confirm_and_cancel_skips_backend`、`test_wifi_lan_checkup_wave2.py::test_wifi_detail_join_guards_already_connected_bssid` |
| `JoinConfirmScreen` 每次都渲染"会断开窗口 ~2–5 秒、TCP 连接会被重置"的提示，取消时绝不调用后端 `associate` | `test_tui_smoke.py::test_wifi_detail_j_opens_join_confirm_and_cancel_skips_backend` |
| 确认后通过 worker 派发 `Backend.associate(ssid, bssid)`，完成后清理 `(joining…)` 状态 | `test_tui_smoke.py::test_wifi_detail_join_confirm_yes_dispatches_associate`、`test_tui_analysis_i18n_v224.py::test_render_associate_outcome_clears_joining_on_success`、`test_ux_resilience_wave4.py::test_wifi_join_worker_does_not_cancel_background_pollers` |
| 企业 / 802.1X 网络：footer 文案提示企业网需用系统 Wi-Fi 菜单加入；按 `j` 只发 notify、不弹确认对话 | `test_tui_smoke.py::test_wifi_detail_enterprise_j_notifies_without_confirm` |

### `wifi-scanning`

| Requirement | 测试 |
|---|---|
| 扫描行带 RSSI / 信道 / 频段 / 加密 / BSSID | `test_helper.py::test_scan_v2_returns_networks_and_iface_meta`、`::test_scan_lowercases_bssid`、`::test_scan_zero_noise_and_zero_rssi_become_none` |
| 遮蔽扫描显示 `(redacted)` 占位符，不沉默 | `tui_snapshot.py::wifi_redacted`（regression-only）；`test_helper.py::test_scan_redacted_row_keeps_bssid_none`（数据通路） |
| Beacon IE 字段可选、可加 | `test_helper.py::test_scan_v2_keeps_ie_fields_none`、`::test_scan_v3_parses_bss_load_and_station_count`、`::test_scan_v3_parses_802_11r_capability_flag`、`::test_scan_v3_rejects_malformed_ie_values` |
| 尊重 CoreWLAN 限流（≥ 7s） | (gap — poller cadence 是配置项，没单测) |
| 哨兵 RSSI 行在到 panel 之前过滤 | `test_ble.py::test_rssi_unavailable_sentinel_filtered`、`::test_rssi_zero_or_positive_dbm_treated_as_invalid`（BLE 侧；`test_helper.py::test_scan_zero_noise_and_zero_rssi_become_none` Wi-Fi 侧） |
| CoreWLAN 漏掉的当前 BSSID 由 poller 合并进结果 | `test_tui_helpers.py::test_merge_current_prepends_when_scan_omits_associated_ap`、`::test_merge_current_replaces_when_scan_already_has_ap`、`::test_merge_current_no_op_when_disconnected`、`::test_merge_current_no_op_when_connection_has_no_bssid`、`::test_merge_current_case_insensitive_match` |
| **fix-bssid-zero-padding** —— 所有产出的 BSSID 经 `normalize_bssid` 规范化为小写补零形式（SCDynamicStore 的不补零拼写自愈；垃圾串小写透传、绝不抛错；None 保持 None）；不补零的 Connection BSSID 与补零的扫描行合并而不是出现重复行 | `test_models.py::test_normalize_bssid_pads_octets`、`::test_normalize_bssid_padded_passthrough`、`::test_normalize_bssid_case_folds`、`::test_normalize_bssid_failsoft_junk`、`::test_normalize_bssid_none`、`test_tui_helpers.py::test_merge_current_unpadded_bssid_match`、`test_dynamic_store.py::test_cached_bssid_normalized` |
| 扫描结果按 BSSID 去重，相同 BSSID 多次出现时保留最强 RSSI 的行 | `test_helper.py::test_scan_dedup_by_bssid_keeps_strongest_rssi`、`::test_scan_dedup_preserves_insertion_order`、`::test_scan_dedup_skips_none_bssid_rows` |
| Tx Rate 空闲缓存：当 `transmitRate()` 返回 0 且仍在同一 AP 时回填上一次非零值 | `test_macos_backend.py::test_tx_rate_idle_cache_substitutes_on_zero_same_ap`、`::test_tx_rate_idle_cache_clears_on_bssid_change`、`::test_tx_rate_idle_flag_false_on_first_zero_with_no_history` |
| Connection 面板在 `tx_rate_idle=True` 时渲染 `（空闲）` 注解 | `test_tui_helpers.py::test_connection_panel_renders_tx_idle_annotation`、`::test_connection_panel_no_idle_annotation_when_flag_false` |
| Connection 面板在 `tx_rate_mbps > max_link_speed_mbps` 时隐藏 `Tx / Max` 行的 Max 半段（macOS 26 上 CoreWLAN 的 `maximumLinkSpeed()` 偶尔会返回过期 / 偏低的值；两个数都展示就成自相矛盾） | `test_tui_helpers.py::test_connection_panel_hides_max_when_tx_exceeds_it`、`::test_connection_panel_shows_both_when_max_ge_tx` |
| **live-selftest-v2-2-3** —— CoreWLAN 与 `SCDynamicStore` 均被遮蔽时，`MacOSWiFiBackend` 通过 helper `connection` / `scan` 缓存补齐当前 `ssid`/`bssid` 并上报 `permission_state == "granted"`；`ConnectionPanel` 标签宽改为 13 格避免 `IP / Router` 与 IP 粘连，并在 Max 被隐藏时隐藏 Tx/Max 差异脚注；`_group_consecutive_ble_seen` 按 `at_launch` 隔离并确保时间顺序 `earliest → latest` 不倒流；`diting scan` 人工输出按信号排序并显示解码后的 BLE 身份；`diting capture` 支持位置会话名；`run_room_checkup` 过滤同射频多 SSID 企业隐藏 VAP 并在中文下本地化原因与提示；单电池 Apple Proximity（如 AirPods Max）输出 `battery_pct`（不伪造 0% 右耳/充电盒）；小米 `0xFCC0` 服务数据解码 UTF-8 设备名；BLE `Closest` 展示解码类别且 `_ble_services_summary` 过滤已映射厂商的 128 位 UUID | `test_live_selftest_v223.py::test_helper_connection_identity_fills_redacted_wifi_and_permission`、`::test_helper_scan_meta_reused_without_extra_connection_probe`、`::test_connection_panel_ip_router_spacing_and_footnote_gating`、`::test_group_consecutive_ble_seen_chronological_and_at_launch_isolated`、`::test_scan_human_output_sorted_and_decoded`、`::test_capture_accepts_positional_session_name`、`::test_checkup_suppresses_colocated_enterprise_hidden_vap_and_localizes_zh`、`::test_airpods_max_single_battery_decode`、`::test_xiaomi_fcc0_decodes_device_name_into_ble_device`、`::test_ble_closest_and_services_summary_polish` |
| **ci-release-and-runtime-reliability** —— `companion unpair/pair --help` 打印帮助且不破坏既有配对、先校验 `--relay` 再删远端通道；`SessionStore` 校验 `pid > 0` 且拒绝布尔值；`setup --json` 未就绪时退出码为 1；`capture start` 先校验参数再拉起进程；`replay --speed 0` 生效并拒绝 `NaN`；`troubleshoot` 对空日志报 `warn` 且不在 `WARN` 下提示链路健康；`status` 在 `Max Link < Tx Rate` 时隐藏矛盾行；`EventLogger` 轮转遇 `OSError` 后不抛 `ValueError`；`ThreatEngine` 识别漫游安全降级、用 `stable_id` 追踪 `follows_you` 且不永久每 5 分钟重报；`EnvironmentMonitor` 跨采样频率融合同位置扰动；`FamiliarityStore._prune()` 保留已信任/静默记录；`LANInventoryPoller` 去重多 IP MAC、切换子网清旧主机、rDNS 超时保留主机名并与 `LatencyPoller` 一样可干净停止；`CameraSessionDriver` 流结束自动清理；`CompanionSink` 串行化 `seq`+入队并在 `mark_unpaired()` 后停止；`ws_client` 重组分片帧并解析无 reason phrase 的 `401`/`403`；Relay 并发 TOFU 无 500 且解绑后阻止通道复活 | `test_runtime_reliability_v224.py` + `relay/test/relay.test.js` |
| **round3-desktop-perf-companion-analysis** —— `LANInventoryPoller` 将 SSDP M-SEARCH 与 ICMP 扫描（`-i 0.01`，并发 64）重叠执行、为已有名称主机去重跳过 rDNS 并按时长缩放 `ssdp_timeout_s`；`CameraSessionDriver` 在流正常 EOF 与 HTTP 401/403 时干净收尾；`RelayClient` 捕获 `http.client.HTTPException` 并在 `post_media`/`poll_commands` 收到 401/403 时标记 `auth_rejected`；`ws_wake_loop` 稳定连接异常断开后仍重置退避；`CompanionSink._sync_state_from_disk` 加锁容错并在外部解绑时关闭；`enable_camera` 在 `camsnap` 后二次核验通道；`build_lan_snapshot_payload` 截断前优先保留本机与网关且 `LanSnapshotThrottle._digest` 包含 SSID；`InsightEngine` 禁止旧事件重复告警、限制队列上限并在切网后短暂抑制 `new_device_cluster`；`ThreatEngine` 忽略空白 SSID 并 LRU 刷新 `_device_epochs`；`_finalize_daily_trend` 将补零跨度上限限制为 366 天；Relay 拒绝非法百分号编码（400）、校验 WS 信封与体积、截断 APNs `detail` 并清理过期 `push_devices` | `test_round3_perf_companion_analysis.py` + `relay/test/relay.test.js` |
| **round4-desktop-tui-backend-polish** —— `MacOSWiFiBackend.get_scan_results()` 修复启动时高密度 BSSID `office` 场景自动识别，`_get_default_router()` 过滤 VPN `link#N` 非 IP 网关；`EventLogger` 轮转遇短暂 `OSError` 后自动恢复写入；`LatencyPoller.wan_skipped_reason` 按 DNS 刷新周期缓存；`_link_score` 按频段隔离同频拥挤度且 `WifiDetailScreen` 用 `_band_bucket` 正确显示 6 GHz；`CameraSessionDriver` 在会话中收到新 preset `camera.start` 时自动重启流；`ThreatEngine` 在 `follows_you` 中附带非敏感 BLE 展示线索；`BonjourPoller` 主动探活不复活已移除服务且过期事件使用脱敏名；`load_scenes_registry()` 对目录/读取异常降级；`troubleshoot slow --json` 在中文下保持英文稳定；详情弹窗补齐标签间距、本地化采样数/BLE/Bonjour 分类、漫游时间转本地时区、加宽 LAN `class` 列至 10、`_baseline_table` 阈值与图例一致并在原始表保留放弃解码的 TXT 键 | `test_round4_tui_backend_polish.py` |
| **perf-startup-runtime-and-ci** —— PEP 562 延迟加载 `diting.__version__` 与 `diting.cli` 子命令分发，使轻量 CLI 启动不引入 `zeroconf`/`yaml`/`rich`/`asyncio` 同时保持 `_CliPackage` 跨子模块 monkeypatch 兼容；`i18n.cell_len` / `fit_cells` ASCII 快速路径与 `rich.cells` 一致；`oui.load_ouis` / `ble.load_vendors` / `_helper._help_mentions` 缓存内置与真实路径读取；`BLEPoller.events()` 取消时回收子进程；`run_room_checkup()` 并行重叠网关审计与 RTSP/HTTP 横幅探测，`probe_dns_health()` 并行探测延迟与 `.invalid`；流式 `parse_jsonl`、O(1) 整小时跳变检测与 `Anonymizer.scrub_text` 缓存正则与旧行为等价；`DitingApp` `enable_mdns`/`enable_lan` 开关消除合成回归快照竞态并避免离屏重复重绘 `EnvironmentPanel` | `test_perf_wave1.py` |
| **core-dedup-and-helper-hardening** —— 统一 XXE 防护 XML 解析器（`_net_probes.safe_parse_xml` / `local_tag` / `check_tcp_port`）、统一 Bluetooth SIG 16 位 UUID 归一化（`_ble_uuid.normalize_ble_uuid16` 校验完整 24 位 SIG 基础后缀）、复用 `_is_rosetta_on_arm64` 与 `LANInventoryPoller.snapshot_hosts()`；Swift helper 改用 `LAContext` 消除编译警告、透传 `DITING_LANG`、补齐 macOS 11+ 定位回调、防 EPIPE 崩溃并保持相机缩放宽高比；Relay WebSocket 缺失通道附着信息时 fail-closed 且 APNs 未配置密钥时安全短路 | `test_core_dedup_wave3.py` + `relay/test/relay.test.js` |
| **ux-resilience-and-cli-polish** —— 全部传感器失败时 `run_room_checkup()` 上报 `verdict="unavailable"` 并抑制误导性安全提示；`checkup --duration` 拒绝缺失或标志型参数；`calibrate --duration` 支持 `Ns`/`Nm`；`_parse_sensors(",,,")` 拒绝空列表；`troubleshoot` 输出可读英文检查项与一致 SNR 阈值；`analysis/render.py` 使用 `pad_cells` 对齐中文列；`GroupedFooter` 仅在 `wifi`/`mdns` 展示 `s Sort` 并在窄屏紧凑排布；详情弹窗页脚标注 `↑/↓` 与 `PgUp/PgDn`；`CompanionScreen` 对 `u`/`r` 启用二次按键确认、遵循 `--no-companion` 且隔离中继报错；`LANProbeConsentScreen` 支持 `n` 取消；`CameraSessionDriver._run_pump` 在真实 `camstream` 子进程中途退出后清理活跃状态 | `test_ux_resilience_wave4.py` |
| **ble-recognition-and-aggregation** —— `_build_device()` 合并去重 `services`/`solicited`/`overflow`、按键合并 `service_data`、保留完整本地名且按融合字段分类与按类型特异度防降级，自动补齐 `device_class`（`Audio`/`Computer`/`Tracker`/`Peripheral`/`Sensor`/`Smart Home`）与 Microsoft CDP/Swift Pair 展示类型，并扩展 Govee/Huawei/Honor/JBL/Bose/Sennheiser/Jabra/Garmin/Fitbit/Huami/Aqara/Tuya/Chipolo/FMDN 识别；`merge_for_display()` 优先按权威静态身份（`service_data_identity`/`ruuvi.mac`/iBeacon）融合、同个性化名称在 ±25 dB 内合并、阻止并发活跃匿名设备或不同加密摘要（`ms_cdp.device_hash`/`appleid_hash`/`find_my.key_fragment`）被误合并、对齐服务 Jaccard 并固定最早 `first_seen` 为集群代表；`BLEPoller._detect_transitions()` 要求 `(last_seen - first_seen) >= presence_gate_s`（根除单包 `seen_for=0s` 幽灵）并补齐已连接外设断开/重连事件；扩展 `bthome`/`mibeacon`/`eddystone`/`huawei`/`ibeacon`/`apple_continuity`/`microsoft_cdp` 解码且保持全部 29 条 `ble-decoder-fixtures.json` 黄金向量通过；`EventLogger` 不再为粗粒度 `ble:vg:` 输出 `stable_id` 且 `ThreatEngine` 跨地点追踪分离式追踪器；`BLEDetailScreen` 校准 AD `0x0A` 发射功率（`-41 dB`）并优先使用 `ibeacon.tx_power`、打开时实时刷新、`BLEHistory` 按时间戳去重、BLE 分类单次计数、`Closest` 对齐 `rssi_smooth`、已连接 ID 显示尾段、去除事件重复厂商前缀并新增 BLE `s` 排序循环 | `test_ble_recognition_aggregation.py` |
| **wifi-lan-checkup-accuracy** —— `EnvironmentMonitor` 按物理射频对多 BSSID 虚拟 AP 的 `rf_stir` 触发与 `co_located` 融合去重；`_merge_current()` 保留 Beacon IE 字段；`_helper.py:_SECURITY` 补全 CoreWLAN 安全模式且 `_link_score()` 兼容过渡加密模式；`macos_backend.py` 支持 Wi-Fi 7 `802.11be`；5 GHz `_recommended_channel()` 计入 40/80/160 MHz 绑定信道且 `emit_scan_summary` 按频段计算 `co_channel_count`；`LANInventoryPoller` 动态解析 `bonjour_poller_provider`、为本机 `self` 行补全 Bonjour 与设备分类并在 LAN 列表与弹窗展示 `upnp_friendly_name`/`nbns_name`；`lan_classify` 修复 SMB Mac、M 系列桌面 Mac 与 Anker 扩展坞误分类；`BonjourPoller` 并发解析服务并在 `reset_network()` 时清理旧网状态；`probe_ssdp()` 优先保留 `upnp:rootdevice`/LOCATION；`run_room_checkup()` 补齐 80 端口横幅与 ONVIF 端口探测、过滤单 SSID Mesh 隐藏回程 VAP、收紧 HTTP 摄像头特征词、将超远距离（`< -85 dBm`）BLE 追踪器降为 `medium` 且 0 映射 UPnP IGD 不触发 `findings`；`troubleshoot` 跳过空闲 `tx_rate` 误报、检查日志监控覆盖并本地化中文 RSSI/SNR；`_PerNetworkAcc` 不再因邻居 `rf_stir` 伪造幻影网络 | `test_wifi_lan_checkup_wave2.py` |
| **tui-ergonomics-and-narrow-layout** —— `DitingApp` 在高度 `< 38` 行时启用 `-short-screen` 响应式布局，确保 80×24 终端下 `BaseListPanel` 至少保留 5 行；四张列表表头与行均启用 `no_wrap=True, overflow="crop"` 以保持点击/滚动 1:1 映射；`GroupedFooter` 在 `< 100` 列启用超紧凑层确保 80 列内仍可见 `?`；`_scan_row_keys()` 为重复的 TCC 脱敏 `#<ch>` 行分配唯一后缀以消除光标死循环；`EventsScreen` 新增 `8`（洞察）过滤键、在页脚展示明确快捷键图例、可视化渲染 `NetworkChangeEvent`（`[NET]`）并在 `DitingApp` 上持久化筛选条件；四个详情弹窗在 `sync_to_app_selection()` 时重置滚动条到 `y=0` 且 `WifiDetailScreen` 同步刷新 `_latest_scan`；`_bonjour_group_hosts()` 忽略主机名大小写并补齐名称省略号；`BonjourDetailScreen` 本地化 `via {trace}` 与解码 TXT 标签；`HelpScreen` 修正 `DITING_LATENCY_WAN_TARGET`、多视图 `s` 排序与 `1–8 / 0` 过滤说明且分隔线不超出 80 列 | `test_tui_ergonomics_wave3.py` |
| **live-r2-ble-discriminators-and-self-class** —— `_ble_discriminator()` 补充解析 Apple Continuity AirPlay 目标（`0x09`）、邻近交互（`0x16`）与配对广播（`0x07`）摘要，且 `merge_for_display()` 不再对无身份摘要的 2 字节 `Find My target` 信标按 RSSI 误合并；`BLEDetailScreen` 对仅含 GATT 服务 UUID 的穿戴设备隐藏空的 `Manufacturer data` 分区；`LANInventoryPoller` 在无 Bonjour 环境下通过缓存的 macOS `sysctl -n hw.model` 为本机 `this Mac` 补齐 `laptop`/`desktop` 分类 | `test_live_r2_convergence.py` |
| **convergence-p1-fixes** —— 四个详情弹窗在后台轮询刷新同一目标时保持滚动位置，仅在切换到不同行时归零，并按弹窗类型限定后台同步与修复 `BLEDetailScreen._section_decoded()` 键值间距；`bthome.py` 修正 `0x56`/`0x5E` 为 2 字节（`uint16`）；`mibeacon.py` 正确解码 `0x1017`（`no_motion_s` 与 `motion=(idle==0)`）及 `0x000F`（`motion=True` 与 `illuminance_lux`）；`BonjourPoller.events()` 保持同 `(type_, name)` 的 FIFO 因果顺序防止 `[update, remove]` 复活已删除服务；`troubleshoot` 补全 `network_changes` 中英文标签；`familiarity_key()` 文档与测试优先级一致 | `test_convergence_p1_wave5.py` |
| **sensing-threats-analytics-stability** —— `assess_ble_surveillance()` 排除已连接/具名 AirPods 及 Apple `0x12` 状态字节标识的 AirPods 信标；`diting scan --lan` 人类输出展示角色/名称、分类、厂商与 MAC；`BLEPoller` 在保持短时防抖的同时按 600 s 冷却过期已离开 ID、钳制集群 `seen_for_seconds >= 0.0`、在 `_assign_to_cluster` 拦截 2 字节短 Find My 合并并加载分层 MA-L/MA-M/MA-S OUI；`InsightEngine.observe()` 丢弃 `network_change` 静默窗内到达事件；`EventLogger` 按 `conn is not None` 判定关联状态（免疫脱敏 `bssid=None` 误判断连）、轮转后回放 `session_meta` 并在重命名失败时恢复 `_bytes_written`、不再为 `ble:vn:` 输出 `stable_id`；`ThreatEngine` 校验非字符串 `device_type` 并提供 `observe_active_ble()`；`LatencyPoller` 通过 `run_daemon` 异步解析 DNS 并在 WAN IP 变更时清空历史；`FamiliarityStore` 用 `_io_lock` 串行化 `flush()`、清理损坏 `last_seen` 并补齐类型防护；`lookup_ap_vendor()` 支持分层 OUI；`analyze()` 将 `yaml`/`auto` 排在 `default` 之上并更新 BLE 术语表 | `test_sensing_analytics_stability_wave6.py` |
| **cli-capture-companion-packaging** —— `build_frozen.py` 改为收集可导入的 PyObjC 包名（`objc`/`Cocoa`/`Foundation`/`CoreWLAN`/`SystemConfiguration`）并用 `find_spec` 守护；`_ensure_helper_ready()` 优先采用 `permission.detect_caps()` 只读状态探测并兼容旧版 helper 回退；`SessionStore` 解析绝对 `capture_path`、拒绝目录型 `--out`、向后台捕获透传 `DITING_LANG`、在 `stop()` 内限时等待退出（支持 `SIGKILL` 升级与透传 `PermissionError`）并提供二进制 `tail_lines` / `tail_lines_with_cursor` 消除 `capture tail -f` 漏行；`capture <action> --help` 正确打印帮助；`companion pair`/`unpair` 容错损坏的 `diting-companion.json`；未配对时 `companion camera on`/`off` 退出 1 并区分 `not_paired`/`error`；`subtitle_chip()` 在解绑后显示 `companion: unpaired`；`stream --help`/非法参数在 `_resolve_scene_and_lan()` 之前短路；`update.fetch_latest_tag()` 在 API 403 时回退直连 `releases/latest` 重定向；`install.sh` 优先尊重 `DITING_LANG` 并剥离重定向 tag 的 `?`/`#` 后缀；启动场景原因、`gateway MAC` 与 `on`/`off` 补齐中英文翻译 | `test_build_frozen.py` + `test_cli_capture_companion_wave7.py` |
| **helper-timeout-cleanup-and-lproj** —— `_helper._run_helper_subprocess()` 在独立 POSIX 进程组（`start_new_session=True`）执行 `scan`/`connection`/`associate`，超时时按 `SIGTERM` → 宽限 → `SIGKILL` 优雅回收；`_helper.associate()` 透传 `DITING_LANG=i18n.get_lang()`；Swift 外层启动器（`WiFiScan.swift`、`WiFiAssociate.swift`）捕获 `SIGTERM` 终止 `/usr/bin/open` 并删除临时文件，同时定期清理超时 5 分钟的 `diting-{scan,conn,assoc}-*` 残留文件；`en.lproj` 与 `zh-Hans.lproj` 的 `InfoPlist.strings` 均补齐 `NSCameraUsageDescription` | `test_helper_timeout_wave8.py` |
| **round5-convergence-fixes** —— `ble.detect_advertisement()` 将 Apple Find My `0x12` 状态字节设备类型 `3` 识别为 `AirPods`（`Audio`）而非 `AirTag`，且 `camera_checkup.assess_ble_surveillance()` 在 Apple 追踪器签名分支防护非追踪器 Apple/AirPods 帧（端到端验证 `update_from_line()` → `assess_ble_surveillance()` 含延迟 SCAN_RSP 命名）；`BLEPoller._detect_transitions()` 仅在活跃设备的 `first_seen - left_at >= 600s` 时过期 `_departed_identifiers`（消除倒退时间戳的 `BLEDeviceSeenEvent`）；`LatencyPoller._resolve_and_update_wan()` 用新 `deque()` 替换而非原地 `.clear()`；无头 `CaptureEngine._fire_network_change()` 向 `ThreatEngine.observe_active_ble()` 同步活跃 BLE 设备；`companion status` 与 `companion camera` 在损坏 `diting-companion.json` 上优雅退出 1 | `test_round5_convergence_wave9.py` |
| **tui-probes-decoders-hardening** —— `DitingApp._fire_network_change()` 改用 `_familiarity_store`（消除切网 P0 `AttributeError`）、向 `EventsPanel` 追加 `NetworkChangeEvent` 并在 `_consume_latency_events()` 中做异常隔离；`DitingApp._on_resize()` 在 `screen_stack[0]` 切换 `-short-screen`；暂停态 BLE/mDNS/LAN 消费者清空丢弃待发事件且三类轮询器用 `deque(maxlen=2000)` 封顶；`r` 重扫在 `mdns`/`lan` 视图不再误触发 Wi-Fi；`gateway_audit.py` 拦截链路本地/IMDS（`169.254/16`）与跨主机 UPnP SSRF（`expected_ip`）并转义 SOAP `service_type`；`_presence_age_text()` 兼容无时区 ISO 时间戳；`CompanionScreen` 在 `DITING_COMPANION=0` 下禁止 `r`/`u`/`c` 远端中继与相机外发请求；`_link_target_text("WAN", ...)` 消除重复 `WAN` 前缀；`_health_line()` 将 `< -75`/`< -67` 与 `usable signal` 与 `_link_score()` 完全对齐；`_channel_hint()` 按频段过滤；`BonjourPoller._maybe_kick_active_probes()` 优先探测最久未刷新的服务；`BonjourDetailScreen.sync_to_app_selection()` 同步跨面状态；`LANProbeConsentScreen` 早触发自动补调度；`EventsPanel` 上限 200 行且回插保滚动位；`mibeacon.py` 将 `0x1019` `0x02` 解码为 `door_open=True` + `door_timeout=True` | `test_tui_probes_decoders_wave10.py` |
| **helper-and-relay-hardening** —— Cloudflare Relay 在 `authorizeOrBind()`/`authorizeExisting()`/`ChannelHub` 原子化拦截已撤销通道、在 `handleUnpair()` 批量删除并等待 `closeAll()`、用流式 `readJsonWithLimit()` 拦截分块 OOM DoS、小写归一化并将 `push_devices` 每通道封顶 16 台、在 `ChannelHub.webSocketClose()` 规范化 RFC 6455 关闭码、改用 `Number.isSafeInteger`、覆写已过期 `(channel, seq)` 冲突、按 Unicode 码点截断推送文案、拒绝纯空白 Bearer 与超长 `channelId` 并加载真实 D1 清理索引（`0006_prune_indexes.sql`）；Swift Helper 构建与运行期契约由编译态 `swift test` + `test_workflow_gates.py` 验证 | `relay/test/relay.test.js` + `test_workflow_gates.py` |
| **ble-permission-observability-and-scan-i18n** —— `camera_checkup._collect_ble_devices()` 在未发现 BLE 设备且蓝牙权限处于 `not_determined`/`denied`/`restricted`、helper `incompatible`/`unavailable` 或 `error`（蓝牙关闭）时输出明确提示并在 `checkup_cmd.py` 中文输出中本地化（`--json` 保持英文）；`sensors_cmd._print_scan_human()` 在中文下本地化结构化传感器报错（`scan --json` 保持英文）且 `_scan_ble()` 通过 `asyncio.to_thread` 异步调用 `bluetooth_authorization_status()`；`CaptureEngine` 与 `DitingApp` 通过 `permission.probe_bluetooth_readonly()` 在 `session_meta` 记录只读 `permissions.bluetooth`，`analysis/render.py` 渲染 `蓝牙权限` 并在蓝牙未授权且 0 事件时将 BLE 覆盖结论显示为 `需要蓝牙权限` | `test_ble_permission_observability.py` |
| **stage0-workflow-surfaces-gate** —— `scripts/workflow_guard.py::check_proposal_surfaces()` 强制校验每个活跃且非搁置的 OpenSpec `proposal.md` 必须包含覆盖全部 6 个端面（`CLI`、`TUI`、`Daemon`、`Menu Bar`、`Relay`、`Mobile`）的 `## Surfaces` 章节，拦截缺节或漏端面，并正确跳过已归档和 `Deferred` 提案 | `test_workflow_gates.py` |

---

## 3. 模块：`diting.network`

把 BSSID 解析为物理 AP 身份。这个模块出过两个真实生产 bug（同 OUI
内 prefix5 撞车；跨 OUI VAP 分配），所以匹配规则承担最重的测试权重。

**覆盖目标：**

- [x] 主规则 —— 前 5 个 octet 匹配 + 最后字节邻近度窗口
- [x] 次规则 —— octets 2..5 匹配 + 同窗口
- [x] 窗口阈值 8（不会跨距离过远的 AP 误命中）
- [x] `radio_overrides` 优先级
- [x] `is_same_ap` 在 OUI 变体之间、规则层级之间的对称性
- [x] `cluster_label` 的芯片位分组
- [x] `band_label` 的 channel→band 映射（2.4 / 5 / 未知）
- [x] `format_bssid` 在已知 / 未知 / None 别名下的渲染
- [x] `load_inventory` YAML 正常路径 + 异常路径

### 测试用例 — `tests/test_network.py`

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_resolve_primary_rule[...]`（10 行参数化） | 5 台用户 AP（4× AX51-E，1× AX60_2）的 2.4 GHz 无线电（mgmt + 1）和 5 GHz 无线电（mgmt + 4）都能解析到正确的 AP 名。 | 主规则在用户 H3C 部署上的完整证明。 |
| `test_resolve_three_aps_in_one_oui_do_not_collapse` | 三台 AP 共享 `40:fe:95:8a:3c:..` 前缀，仅最后 mgmt 字节不同（07 / 15 / 54）。每台 AP 的无线电都解析到*它自己*的名字，而不是全部回到第一台。 | 修复 prefix5 单独匹配整段 OUI、`resolve` 总返回列表第一项的 bug 的回归 —— 该 bug 把 B2 / 3F 无线电误标成 B1。 |
| `test_resolve_outside_window_returns_none` | 最后字节为 `0x40`，远在任意 mgmt MAC 的 +8 窗口外的 BSSID，**不**会被 prefix5 偶然相同的某台 AP 命中。 | 窗口阈值阻止主规则把无关 BSSID 拉进来。 |
| `test_resolve_secondary_rule_cross_oui[...]`（5 行参数化） | H3C 「内部」SSID 在 `44:fe:95:..`，但芯片序号位（位置 2..5）与 `40:fe:95:..` mgmt MAC 一致，所有变体都能解析。 | 次规则的证明。没有它，用户截图里的 `H3C_89C7DF_WIFI5` 会显示成陌生 AP。 |
| `test_resolve_unrelated_returns_none`（5 行参数化） | 邻居 AP（`82:48:3b:..`、`c2:91:7c:..` 等）以及 `None` 都不会命中清单条目。 | 防误命中 —— 邻居不能被显示成自家 AP。 |
| `test_radio_overrides_win_over_rule_match` | 一个本来会被主规则命中的 BSSID，被 `radio_overrides` 中的显式条目覆盖。 | 文档化 escape hatch 的优先级。对随机化无线电 MAC 的厂商至关重要。 |
| `test_radio_overrides_case_insensitive` | 小写 key 的 override 能命中大写 BSSID 查询。 | YAML 编辑器和厂商文档大小写混用，查询不应敏感。 |
| `test_is_same_ap_within_inventory` | 解析到同一 AP 名的两个 BSSID 返回 True；解析到不同 AP 名返回 False。 | 驱动漫游分类 —— 同 AP 切频段还是跨 AP 漫游。 |
| `test_is_same_ap_cross_oui_within_inventory` | 一个 40: BSSID 与一个 44: BSSID 解析到同一 AP，被认作同一 AP。 | 专门测试频段切换分类在 H3C 跨 OUI 布局下仍然成立。 |
| `test_is_same_ap_neither_in_inventory_falls_back_to_prefix` | 双方都不在清单里时，回落到 prefix5 / 中段 4 字节聚簇。 | 让漫游分类在没配 `aps.yaml` 的全新安装上也能工作。 |
| `test_is_same_ap_mismatch_when_one_resolves` | 即便前缀相同，一方解析到另一方解析不到，仍判为**不同** AP。 | 防止未加别名的邻居因为芯片前缀偶然一致就被合并到已知 AP。 |
| `test_band_label[...]`（9 行参数化） | 信道 1、6、14 → 2.4G；36、157、177 → 5G；15、200、None → None。 | 信道→频段映射的边界覆盖。驱动 `band` 列表头。 |
| `test_cluster_label_groups_chip` | 5 个跨 40: / 44: 前缀但共享 octets 3..5 的 BSSID 折叠到同一 `?XX:YY:ZZ` 标签。 | 自动发现把同芯片所有无线电分到一组，无需清单。 |
| `test_cluster_label_separates_unrelated` | 三台不同物理邻居 AP 各自获得独立聚簇标签。 | 防止「邻居全部看起来像同一 AP」。 |
| `test_cluster_label_none_or_malformed` | None → `?`；非 MAC 字符串 → `?`。 | 防御性：函数永不抛异常。 |
| `test_format_bssid_known_with_band` | 命中清单的 BSSID 渲染成 `<AP-name> (<band>) (<bssid>)`。 | Connection 面板显示的完整身份字符串。 |
| `test_format_bssid_unknown_passthrough` | 未命中别名的 BSSID 直接渲染为原始 MAC，不附加 `?` 前缀。 | 在用户只看到一台 AP 的位置避免出现混淆。 |
| `test_format_bssid_none` | None 渲染为字面值 `n/a`。 | 已断开或完全被遮蔽的状态。 |
| `test_load_inventory_missing_file_returns_empty` | `load_inventory(<missing>)` 返回空清单，而不是异常。 | 首次运行的 UX：没有 `aps.yaml` 应当友好。 |
| `test_load_inventory_well_formed` | 正确的 YAML（含 `aps:` 与 `radio_overrides:`）能 round-trip 到正确结构。 | 文档化 schema 的正常路径证明。 |
| `test_load_inventory_missing_keys_raises` | 只有 `name` 没有 `mgmt_mac` 的 AP 条目抛 `ValueError`。 | 编辑笔误必须显式失败，不能静默生成半配置清单。 |
| `test_load_inventory_top_level_must_be_mapping` | 顶层是 YAML 列表会抛 `ValueError`。 | 同样的「显式失败」契约。 |

---

## 4. 模块：`diting._helper`

承担与 Swift sidecar 的子进程协议。Wire format 向前兼容（helper 的
`schema` 字段），所以同时测 v1（`interface` 是字符串）与 v2（`interface`
是字典）两种形态。

**覆盖目标：**

- [x] JSON schema v1 ↔ v2 兼容
- [x] 身份字段隐藏处理（None vs 已填）
- [x] CWNetwork「0 表示无测量」哨兵的归一化
- [x] BSSID 大小写归一化
- [x] 健壮性：JSON 损坏、非零退出、超时
- [x] `has_permission` 启发式（任意一行 BSSID 已填即为已授权）
- [x] `bundle_path` 从二进制路径中提取
- [x] `find_helper` 搜索顺序对 `DITING_HELPER` 的尊重

### 测试用例 — `tests/test_helper.py`

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_scan_v2_returns_networks_and_iface_meta` | Schema v2 payload（interface 字典含 country / hardware）解析为 ScanResult 列表与非空 meta 字典。 | 当前 helper 输出的主用例。 |
| `test_scan_v1_iface_string_yields_empty_meta` | Schema v1 payload（interface 是普通字符串）网络解析正确，meta 字典为空而不是崩溃。 | 与 v2 schema 之前构建的旧 helper 兼容。运行 `uv run diting` 升级后旧的 `/Applications/diting-tianer.app` 仍能用。 |
| `test_scan_zero_noise_and_zero_rssi_become_none` | helper 输出的 noise / RSSI 为 `0` 在 Python 侧归一化为 `None`。 | CoreWLAN 用 `0` 表示「无测量」；原样透传会让面板显示「0 dBm」（看起来像满信号）。 |
| `test_scan_lowercases_bssid` | JSON 里的大写 BSSID 在 `ScanResult.bssid` 里变小写。 | 清单查询大小写不敏感的前提是数据在入口处归一化。 |
| `test_scan_redacted_row_keeps_bssid_none` | 缺 `ssid` / `bssid` 字段（helper 没拿到「定位」授权）的网络条目，ScanResult 两字段都是 None，其他字段保留。 | 没授权时 RSSI / 信道仍能透传；面板的「(redacted)」标签依赖这一形态。 |
| `test_scan_malformed_json_returns_empty` | stdout 是垃圾字符 → `([], {})`。 | helper 异常不能让 TUI 崩溃。 |
| `test_scan_nonzero_exit_returns_empty` | 非零退出码 → `([], {})`。 | 同上。Backend 会回落到直接 CoreWLAN。 |
| `test_scan_subprocess_timeout_returns_empty` | `subprocess.TimeoutExpired` → `([], {})`。 | 卡住的 helper 不能无限阻塞轮询。 |
| `test_has_permission_true_when_any_bssid_populated` | 至少一行 BSSID 已填 → `True`。 | 自动启动流程里的 liveness 探测。 |
| `test_has_permission_false_when_all_redacted` | 每行 BSSID 都是 None → `False`。 | 驱动首次启动时弹授权流程。 |
| `test_has_permission_false_on_subprocess_error` | OSError（helper 二进制不存在 / 不可执行）→ `False`。 | 防御性：未授权与 helper 缺失在此处不可区分。 |
| `test_bundle_path_extracts_app_dir` | 给定 `<bundle>.app/Contents/MacOS/binary` 内的路径，`bundle_path` 返回 `.app` 目录。 | 让自动启动流程仅凭找到的二进制就能 `open` 该 bundle（触发系统授权弹窗）。 |
| `test_bundle_path_none_for_loose_binary` | 不在任何 `.app` 内的二进制返回 None。 | 对限制如实告知 —— 没有 bundle 就没有 UI 可以触发。 |
| `test_find_helper_env_override_wins` | `DITING_HELPER` 指向 bundle 的 path 胜过任何标准安装位置。 | 文档化的覆盖优先级。 |
| `test_find_helper_env_override_can_point_at_binary` | 环境变量也可以直接指向可执行文件，而不只是 bundle。 | 开发循环便利。 |
| `test_find_helper_returns_none_when_nothing_present` | 环境变量指向不存在的路径 + `HOME` 重定向走 → `None`。 | 自动启动会 fall through 到构建路径。 |

---

## 5. 模块：`diting.tui`（helpers）

附近 AP 面板使用的纯数据变换。TUI 装配本身由第 6 节的冒烟测试覆盖。

**覆盖目标：**

- [x] `_merge_current` 在扫描漏掉当前 AP 时自动合成
- [x] `_merge_current` 在扫描已包含当前 AP 时替换，并保留
      Connection 侧权威值
- [x] `_merge_current` 在断开或 BSSID 未知时为 no-op
- [x] `_group_by_ap` 既能聚簇清单匹配，也能聚簇跨 OUI 变体
- [x] `_group_by_ap` 把用户当前所在的组浮到第 0 位
- [x] `_group_by_ap` 其余按最佳 RSSI 降序
- [x] `_group_by_ap` 组内按 RSSI 降序
- [x] `_group_by_ap` 把未加别名的行折叠到 cluster_label 下

### 测试用例 — `tests/test_tui_helpers.py`

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_merge_current_prepends_when_scan_omits_associated_ap` | CoreWLAN 扫描返回的是其他 AP 的行；当前 AP 作为 Connection 派生的合成行被前置插入。 | 最常见的生产场景 —— macOS 经常把已关联 AP 从扫描输出中漏掉。用户必须始终看到自己的行。 |
| `test_merge_current_replaces_when_scan_already_has_ap` | 扫描已经包含当前 AP，但 RSSI / 信道是旧值；合并后该 BSSID 只出现一次，并使用 Connection 侧的值。 | 避免面板对同一 BSSID 显示「ch 161 / -80」而 Connection 显示「ch 157 / -50」 —— DFS 跳频会让两份快照不同步。 |
| `test_merge_current_no_op_when_disconnected` | Connection 是 `None`；扫描列表原样返回。 | 已断开的状态不应该合成出一行幻影行。 |
| `test_merge_current_no_op_when_connection_has_no_bssid` | Connection 的 `bssid=None`（被完全遮蔽且无 helper）；扫描列表原样返回。 | 没有去重 key 时不能合成。 |
| `test_merge_current_case_insensitive_match` | Connection BSSID 小写、扫描 BSSID 大写 —— 去重仍然命中。 | 扫描有时来自 CoreWLAN 是大写，而 Connection 路径归一化为小写。 |
| `test_group_by_ap_clusters_inventory_matches` | 三个都解析到同一 AP 的 BSSID（含一个 44:* 跨 OUI 变体）形成一个三行的组。 | 证明分组使用与 UI 其他地方相同的 `resolve()` 路径。 |
| `test_group_by_ap_separates_distinct_aps` | 来自两台 AP 的两个 BSSID 进入两个组。 | sanity 检查。 |
| `test_group_by_ap_floats_current_to_first` | 一台弱信号 (-80) 的当前 AP 排在强邻居 (-30) 上方。 | 用户自己的 AP 必须能一眼找到，无视信号。 |
| `test_group_by_ap_otherwise_sorts_by_best_rssi` | 没有当前 AP 时，组按各自最强成员排序。 | 默认阅读顺序 = 「附近且强」。 |
| `test_group_by_ap_within_group_sorts_by_rssi_desc` | 同一 AP 桶内行强信号在前。 | 让用户能找到通向那台 AP 的最佳无线电。 |
| `test_group_by_ap_unaliased_uses_cluster_label` | 共享 octets 3..5 的两个 BSSID（如带两个 BSSID 的邻居）折叠到同一 `?XX:YY:ZZ` 聚簇 —— 该 key 以 `?` 开头，渲染时会用 dim 样式。 | 无清单分组 + 渲染样式契约。 |
| `test_group_by_ap_empty_input` | 空输入 → 空组列表。 | 防御性。 |

#### BLE 诊断辅助函数

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_ble_visible_line_counts_total_connectable_anonymous` | Visible BLE 行报告设备总数、可连接数、匿名数（无厂商 + 无名字）。 | 驱动 BLE 诊断面板的第一行。 |
| `test_ble_vendors_line_top_four_plus_unknown` | Vendors 行显示头四个厂商（按头数）外加 `? N` 尾巴标无厂商设备。 | 压缩长尾的同时不丢未知设备。 |
| `test_ble_categories_line_groups_by_service_category` | 多服务设备（Apple Watch 同时跑 HID 和心率）每个桶只计一次；无类别设备汇入「N 其他」。 | Categories 行必须如实反映人口分布。 |
| `test_ble_categories_line_includes_deep_id_types` | Categories 行把 schema-3 的 `type`（iBeacon、AirTag …）和 `device_class`（iPhone …）和 service-UUID 类别一起统计。 | iBeacon 不广告 service UUID；不算它就永远体现不出来。 |
| `test_ble_closest_line_picks_strongest_rssi` | Closest 行用名字 + 厂商标出 RSSI 最强的设备。 | 最快回答「我旁边有什么」。 |
| `test_ble_closest_line_falls_back_to_anonymous_label` | 最强设备没名字也没厂商时，行仍显示 RSSI，并贴 `(anonymous)` 标签。 | 对不知道的事情诚实，但不丢这一行。 |
| `test_ble_diagnostic_lines_returns_four_rows` | 不带 connected 时分发器返回 4 行。 | 布局不变量 —— 面板 min-height 按 4 行算；多一行就挤掉别的。 |
| `test_ble_diagnostic_lines_adds_connected_row_when_present` | 给 `connected` 非空时追加第五行总结已连接外设。 | v0.6.0 规范的「仅当有已连接外设时显示第五行」规则。 |
| `test_ble_label_summary_prefers_type_over_service_category` | 带 `type="AirTag"` 与 service `FD5A` 的设备显示为 `AirTag · Find My`。 | 「这是什么」标签领头；类别给上下文。 |
| `test_ble_label_summary_falls_back_to_service_category_when_no_type` | 无 type / device_class → 标签就是 service-UUID 类别。 | 非 Tier-1 设备的 v0.5.0 行为保持。 |
| `test_ble_label_summary_uses_device_class_when_no_type` | Apple Nearby Info 只给 `device_class`；摘要拿出 `iPhone` / `Mac` / `Apple Watch`。 | 替换 v0.5.0「Apple, Inc.（匿名）」体验。 |
| `test_ble_connected_line_counts_peripherals_and_categories` | Connected 诊断行报外设总数 + 每类别细分。 | 驱动「已连接  3 个外设 · 2 音频 · 1 HID」渲染。 |

---

## 5b. 模块：`diting.ble`

异步 BLE 扫描层。承担 JSONL 行解析、滚动设备表 TTL、轮换 UUID 模糊
合并、厂商查找、服务类别推断。Swift 辅助子进程通过 `BLEPoller(_spawn=...)`
测试钩子在 spawn 边界被 mock，套件在没有蓝牙硬件的 Linux CI runner
（以及没授权 helper 的 macOS runner）上都能跑。

**覆盖目标：**

- [x] JSONL 行解析 —— 每个广告字段都能正确填充 BLEDevice；后续广告
      会保留 `first_seen` 并自增 `ad_count`。
- [x] 厂商查找 —— Apple 公司 ID 能解析；未知 / None 输入友好处理。
- [x] 打包好的厂商 JSON 至少包含 Apple 一条 —— 防止 `make update-vendors`
      把文件写崩。
- [x] 服务类别推断 —— 已知 16-bit UUID 映射到可读名字；长格式
      （128-bit）能归一化；未知 UUID 原样透传。
- [x] 衰减 / TTL —— 超过 ttl_s 没看到的设备从快照里掉出去；ttl_s
      之内的保留。
- [x] 模糊合并 —— `(vendor_id, name)` 一致且 RSSI 在 ±10 dB 内折叠
      成一行，`ad_count` 求和、`merged_count` 记录数量；窗外条目
      保持独立；完全匿名（厂商和名字都为空）的设备永不合并。
- [x] 快照按 RSSI 降序排序。
- [x] 权限被拒绝 —— 既支持 JSON 错误行，也支持子进程退出码 3 ——
      都能干净地把 `permission_state` 翻成 `"denied"`。
- [x] 子进程崩溃 —— 不抛异常；后续快照保持稳定。
- [x] helper 二进制不存在 —— 状态翻成 `"unavailable"`，快照继续发出。
- [x] JSON 行损坏 —— 静默跳过；后续合法行正常解析。

### 测试用例 — `tests/test_ble.py`

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_parse_advertisement_populates_all_fields` | 一条合法 JSONL 事件能产出 BLEDevice，每字段填充正确，identifier 转小写。 | 主解析器证明 —— helper 输出的 wire format。 |
| `test_parse_subsequent_advertisement_carries_history` | 同一 identifier 的后续广告保留 `first_seen` 并自增 `ad_count`，`last_seen` 推进。 | 广告速率 / 持续时间驱动面板的「X 秒前」列与合并启发式稳定性。 |
| `test_lookup_vendor_known_company_id` | Apple 公司 ID 解析为 "Apple, Inc."。 | 最常见 BLE 厂商的 sanity 检查。 |
| `test_lookup_vendor_unknown_returns_none` | 未分配的公司 ID 返回 None。 | 让 renderer 回落到原始 ID 让用户自查。 |
| `test_lookup_vendor_none_input_returns_none` | 「无 manufacturer data」（最常见 BLE 状态）静默处理。 | 防御性 —— 函数永不抛异常。 |
| `test_load_vendors_ships_apple_id` | 打包的 JSON 包含 76 → "Apple, Inc."。 | 防止 `make update-vendors` 写出空 / 错误文件。 |
| `test_service_category_heart_rate` | `180D` → `"Heart Rate"`。 | 规范要求的类别映射。 |
| `test_service_category_hid` | `1812` → `"HID"`。 | 规范要求的类别映射。 |
| `test_service_category_unknown_passthrough` | 未知 UUID 原样返回。 | 对不知道的事情如实告知。 |
| `test_service_category_long_form_normalised` | `180D` 的 128-bit Bluetooth SIG 基础格式也能解析为 `"Heart Rate"`。 | macOS 两种格式都可能给，查找必须都命中。 |
| `test_expire_drops_unseen_devices` | `last_seen` 早于 `ttl_s` 的设备从快照里删除。 | 让面板不再囤积已经走掉的旧行。 |
| `test_expire_keeps_recent_devices` | `ttl_s` 之内看到的设备保留。 | 边界 sanity —— 只在过期时丢弃。 |
| `test_merge_folds_same_vendor_and_name_within_rssi_window` | 两条 `(vendor_id, name)` 一致、RSSI 在 ±10 dB 内的条目合并成一行；`ad_count` 求和，`merged_count = 2`。 | 模糊合并的主证明 —— 驱动 (合并 N) 徽章。 |
| `test_merge_keeps_distant_rssi_separate` | 标识相同但 RSSI 相差 > 10 dB 的两条保持独立。 | 极可能是不同房间的不同物理设备；合并就成了说谎。 |
| `test_merge_does_not_combine_anonymous_devices` | 厂商和名字都为空的设备永不合并。 | 否则会把附近所有匿名信标全部合到一起 —— 规范要求「绝不静默回退」。 |
| `test_merge_sorts_by_rssi_descending` | 合并后的列表按信号强度排序。 | 最近的设备永远在面板顶部。 |
| `test_permission_denied_line_surfaces_state` | 含 "unauthorized" 的 JSON 错误行让 `update_from_line` 返回 `"permission_denied"`。 | 驱动 BLE 面板「(需要蓝牙权限)」占位。 |
| `test_permission_denied_via_subprocess_exit_code` | helper 以退出码 3 结束 —— poller 把 `permission_state` 翻成 `"denied"`。 | 不论 helper 走哪条信号通道都得到一致结果。 |
| `test_subprocess_crash_does_not_raise` | helper 中途被 SIGKILL（137）后 poller 安静下来 —— 后续快照空，不抛异常。 | 系统蓝牙重启时的 SIGKILL 不能拖垮 TUI。 |
| `test_helper_binary_missing_marks_unavailable` | spawn 时抛 OSError 让状态翻成 `"unavailable"`；快照继续发。 | 首次启动、helper 还没构建 / 授权时的情形。 |
| `test_malformed_line_skipped_subsequent_parsed` | 垃圾行被跳过；下一条合法行能正常解析。 | helper 行损坏（编码异常、半截写入）不能卡死解析器。 |
| `test_line_without_id_field_skipped` | 缺 `id` 的 JSON 对象被跳过，不会抛异常。 | 防御 helper schema 漂移。 |
| `test_detect_ibeacon_from_apple_manufacturer_payload` | 以 `4c0002...` 起头的 Apple 厂商载荷通过 `detect_advertisement` 解析为 `type="iBeacon"`。 | 最常见 BLE 格式的 Tier-1 deep-ID。 |
| `test_detect_airtag_apple_type_0x12_with_find_my_service` | Apple 类型 `0x12` 带 owner-paired 长度的载荷被标为 `AirTag`；Find My service 进一步确认。 | 替换 v0.5.0 「Apple, Inc.（匿名）Find My」墙为可操作标签。 |
| `test_detect_find_my_target_short_payload` | 没有 AirTag 长度签名的短 Find My 广播（lost-mode 信标）退化为 `Find My target`。 | 识别格式但对子类型保持诚实。 |
| `test_detect_eddystone_url_from_helper_supplied_type` | 一行 schema-3 JSON 带 `type="Eddystone-URL"` 通过 `update_from_line` 传到 `BLEDevice.type`。 | helper 端通过 service-data 字节做检测；Python 端只负责传播。 |
| `test_detect_eddystone_generic_from_service_uuid_only` | 没有帧字节时，`service_uuids=["FEAA"]` 回落到通用 `Eddystone` 标签。 | 兼容路径；0.6.0 之后的 helper 会更细化。 |
| `test_detect_tile_from_feed_service_uuid` | Tile 信标广播 `FEED` 或 `FEEC` 解析为 `type="Tile"`。 | Tier-1 规范类别。 |
| `test_detect_smarttag_samsung_company_id_disambiguates_fd5a` | 仅 `FD5A` 有歧义（Apple Find My vs Samsung SmartTag）；Samsung 公司 ID `0x0075` 翻转为 SmartTag。 | 规范明确要求的去歧规则。 |
| `test_detect_swift_pair_microsoft_company_id_plus_leading_byte` | Microsoft 公司 ID `0x0006` + 首字节 `0x03` → `Swift Pair`。 | Tier-1 规范类别。 |
| `test_apple_nearby_info_device_class[iPhone,iPad,Mac,Apple TV,HomePod,Apple Watch]`（6 行参数化） | Apple 类型 `0x10`（Nearby Info）action 字节高 4 位映射到六种设备类别。 | 来自 `furiousMAC/continuity` 的逆向；回答「这台 Apple 设备是什么」。 |
| `test_connected_line_routes_to_connected_dict_only` | `{"connected": true, ...}` 行进入 connected dict，绝不进 advertising dict。 | 两段面板布局的洁净；混流会破坏布局。 |
| `test_connected_entries_skip_advertising_ttl` | `expire_devices` 只看 advertising dict；connected 条目不受时间影响。 | 不同来源不同生命周期。 |
| `test_connected_snapshot_sentinel_prunes_disappeared_entries` | 带新 `ids` 列表的 `connected_snapshot` 剪掉已不再连接的条目。 | 用户刚关掉的外设不能在面板里残留。 |
| `test_schema_2_json_back_compat_type_and_device_class_default_none` | schema-2 的 JSON 行（无 `type` / `device_class`）正常解析，两个字段默认 `None`。 | 刚升级 TUI 但还没重建 helper bundle 的状态保持可用。 |
| `test_mixed_stream_routes_each_line_to_correct_bucket` | advertising 与 connected 混流时，每行按到达顺序独立路由。 | helper 真实输出节奏下的路由正确性。 |
| `test_ble_scan_update_propagates_connected_through_poller` | poller 的快照循环输出的 `BLEScanUpdate.connected` 反映运行中的 connected dict。 | BLEPanel 读取此字段渲染 Connected 段。 |

---

## 5c. 模块：`diting.latency`

延迟探针轮询器。覆盖 ICMP 输出解析、尖峰 / 丢包风暴检测、滚动窗口
聚合，以及来自真实网络（家用 / 企业 / Cloudflare DoH /
多解析器 / 无 DNS / 空列表 / 数据畸形）的七种 DNS 自动检测形态。
所有 subprocess 调用与 SCDynamicStore 读取都在模块缝处 mock。

**覆盖目标：**

- [x] `_parse_ping_time_ms` 小数 / 整数 / `time<1.0` / 缺失
- [x] `LatencyPoller._ping_once` 成功记录 rtt
- [x] `_ping_once` 非零退出 / 没有 `time=` / subprocess 错误均记为
      丢失
- [x] `aggregate` 中位数 / 丢包% / MAD 抖动
- [x] `aggregate` 空窗口返回 None
- [x] `detect_latency_spike` 同时满足两阈值（200 ms 且超过中位数 5
      倍）
- [x] `detect_loss_burst` 5 中 3 规则
- [x] `LatencyPoller.stop`
- [x] DNS 自动检测：典型家用（DNS == 网关 → None）
- [x] DNS 自动检测：企业内网解析器
- [x] DNS 自动检测：Cloudflare DoH
- [x] DNS 自动检测：多解析器 + 网关排首位
- [x] DNS 自动检测：SCDynamicStore 返回 None
- [x] DNS 自动检测：ServerAddresses 为空
- [x] DNS 自动检测：数据畸形（None / int / object 条目）
- [x] `DITING_LATENCY_WAN_TARGET` 环境变量优先于自动检测
- [x] DNS 刷新节奏（注入时钟，不睡真表）
- [x] 显式 `wan_ip=` 完全禁用刷新
- [x] `wan_skipped_reason` 区分 `no_dns` 与 `dns_eq_gateway`
- [x] `_scutil_dns_fallback` 解析 resolver-#1 nameserver，遇到 #2
      停止

### 测试用例 — `tests/test_latency.py`

按上面每行一项，共 27 项。

---

## 5d. 模块：`diting.environment`

RF 扰动检测器。所有测试用确定时间戳的 RSSI 序列，让滚动窗口数学
完全可重现。

**覆盖目标：**

- [x] σ 越界触发 `RFStirEvent`
- [x] σ 没越界保持安静
- [x] 模式自动分类（co_located / spatial_channel / ignored）
- [x] 冗余融合：两个 co_located AP 同时跳变 → high
- [x] 单 AP 的 co_located 跳变 → medium
- [x] spatial-channel 事件标签为 AP 在 inventory 里的名字
- [x] 校准基线覆盖自适应
- [x] `baseline_summary()` 形态
- [x] -85 dBm 以下的 AP 不参与 σ 计算
- [x] `aggregate_sigma` 标签 `active` / `quiet` / `stable`
- [x] `write_calibration` / `load_calibration` 往返
- [x] `load_calibration` 找不到文件返回 `{}`

### 测试用例 — `tests/test_environment.py`

按上面每行一项，共 13 项。

---

## 6. TUI 冒烟

通过 Textual 的 `run_test` pilot 做端到端。fake backend 保证测试在
没有 Wi-Fi 的 CI runner 上和真 Mac 上行为一致。

**覆盖目标：**

- [x] App 能干净地 compose / unmount
- [x] 每个绑定（`q` / `p` / `r` / `s` / `c` / `?` / `n`）都不会抛异常；`h` 被特意置空（no-op）
- [x] Help 模态能通过 Esc 与再次按 `h` 关闭
- [x] Help 模态确实进入了 screen stack
- [x] `scan_interval` 构造参数能贯穿到 poller
- [x] `n` 在 Wi-Fi 扫描与 BLE 视图之间切换第三块面板；两个 widget
      始终 mount，只翻 `display`

### 测试用例 — `tests/test_tui_smoke.py`

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_app_boots_and_quits` | compose、mount、渲染一次、按 `q`、退出。 | App 已接好的最小证明 —— 防止单元测试抓不到的导入期 / mount 期错误。 |
| `test_pause_and_resume` | 连按两次 `p`。 | 暂停状态变化不会让恢复后的渲染崩溃。 |
| `test_force_rescan_does_not_crash` | 按 `r`。 | poller 的 `force_rescan` 路径能跑通。 |
| `test_cycle_sort_modes` | 连按两次 `s` 并校验 `app._sort_mode` 按 `ap -> signal -> ap` 切换。 | 两种排序都能渲染完成。与第 5 节 `_group_by_ap` 互相印证。 |
| `test_help_modal_question_mark_to_close` | 按 `?` 打开，再按 `?` 关闭，校验 `HelpScreen` 栈深度 `1 -> 0`。 | 模态内的便利绑定。 |
| `test_help_modal_renders_through_pilot_query` | 打开模态后通过 `app.screen_stack` 断言恰好一个 HelpScreen 在栈上；关闭后断言为 0。 | 防止「绑定回调跑了但 widget 没真正 mount」的回归。 |
| `test_pressing_h_is_a_no_op` | 按 `h`，断言屏栈仍在主视图上。 | 锁住 `h` → `?` 的重绑；`h` 留给将来的视图内快捷键。 |
| `test_custom_scan_interval_threads_through` | 构造 `DitingApp(..., scan_interval=4.5)` 后检查 `app._poller._scan_interval`。 | `DITING_SCAN_INTERVAL` 环境变量最终落到这里；如果 kwarg 路径静默丢值，没人会发现。 |
| `test_toggle_view_swaps_third_panel` | 按 `n` 从 Wi-Fi 扫描视图切到 BLE 视图，再按一次切回。同时断言两个面板的 `display` 标志与 `app._view_mode`。 | 锁定规范的「原地切换」行为 —— 任一面板都不 unmount，两侧消费者状态都能在切换中保留。 |
| `test_ble_panel_renders_both_connected_and_advertising_sections` | 灌入 `_latest_ble`（advertising）与 `_latest_ble_connected`（connected），按 `n`，断言 BLEPanel 主体里同时出现 `Connected (1)` 与 `Advertising (1)` 两段标题以及各一行设备。 | v0.6.0 两段渲染的端到端证明 —— 这里坏掉就破坏了规范的第二个问题（「现在到底连着什么」）的答案。 |
| `test_events_modal_open_and_close` | 按 `m` 打开 EventsScreen，按 Esc 关闭。 | 锁定 v0.7.0 的模态绑定，方式与 `test_help_modal_renders_through_pilot_query` 锁定帮助绑定一致。 |
| `test_diagnostics_renders_link_line_when_latency_data_available` | 构造延迟聚合 + 一个环境元组，调用 `panel.update_environment(..., link=, env=)`，确认渲染主体里出现 `Link`、`gw 14 ms`、`Environment`、`stable`。 | 诊断面板必须能接住新元组而不是默默丢弃 —— 这是消费者与渲染器之间的 v0.7.0 契约守门员。 |
| `test_unified_events_panel_renders_roam_and_stir_interleaved` | 把一个 `RoamEvent` 与一个 `RFStirEvent` 推进统一面板；断言渲染输出里同时出现 `[ROAM]` 和 `[STIR]` 前缀加上 location 标签。 | 「漫游日志」改名为「事件」之所以可以，是因为两种事件类型都能透过同一个 widget 正确渲染。 |

---

## 7. 运行

```bash
uv run pytest                            # 全套
uv run pytest tests/test_network.py      # 单模块
uv run pytest -k "merge_current"         # 名字子串过滤
uv run pytest -v                         # 每条用例一行 PASSED
uv run pytest -x                         # 首个失败即停
uv run pytest --tb=long                  # 完整 traceback
uv run pytest --collect-only -q          # 只列用例不跑
```

CI 在 macos-latest × Python 3.11 / 3.12 / 3.13 上对每次 push 与 PR
跑 `uv run pytest`。见
[`.github/workflows/test.yml`](../../.github/workflows/test.yml)。

---

## 8. 新增测试

迭代 diting 的工作流：

1. **先改本文档。** 在合适的模块小节里加新行。用平实语言描述场景，
   并解释为什么重要（修了什么 bug？维护什么 UX 不变量？与哪个模块的
   契约？）。
2. **翻译成代码。** 在对应的 `tests/test_*.py` 文件里以同名 + 同
   docstring 实现。
3. **本地跑。** push 之前 `uv run pytest` 必须全绿。
4. **CI 跑同一份。** 推送 + 开 PR 会触发 `tests` workflow。

行为变更时：

1. 找出本文档中被该变更失效的行。
2. 更新行的「场景」/「为什么重要」以反映新行为。
3. 改测试代码。
4. 如果该变更修了一个新 bug，新增一行「regression」并附 bug 一句话
   描述。

删除 / 合并测试时：

- 在同一个 commit 里删除文档中的对应行。本文档存在的主要价值就是
  防止测试用例与文档的漂移。

---

## 8b. 工作流、OpenSpec 与词典卫生门禁（`test_workflow_gates.py`、`test_i18n.py`、`test_splash.py`）

| 测试 | 场景 | 为什么重要 |
|---|---|---|
| `test_openspec_verdict_passes_when_all_valid` | 健康的 OpenSpec 2.2.0 JSON 报告（rc=0） | 确认锁版本校验器对健康 spec 返回 `"ok"` |
| `test_openspec_verdict_exempts_legacy_length_warning_only` | 仅含历史 `>500 chars` 长文 warning（rc=1） | 防止上游 CLI 长文提示误伤未改动历史 spec |
| `test_openspec_verdict_exempts_prefixed_change_length_warning` | delta change 带 `ADDED "..."` 前缀的历史长文 warning | 保证在途/暂缓 change 在 `--changes` 下正常校验 |
| `test_openspec_verdict_blocks_placeholder_purpose_warning` | JSON 输出含占位 `Purpose` warning | 保证除长文外的所有 warning 仍在 `--strict` 下阻断 |
| `test_openspec_verdict_flags_launcher_or_root_mismatch_as_tool_failure` | 非 JSON 报错或 root 路径不匹配 | 区分工具/网络故障（exit 2）与真实规范错误（exit 1） |
| `test_workflow_guard_passes_on_real_repo` / `..._catches_fat_pointer_and_missing_skills` | 真实仓库 + 模拟损坏指针/缺失 skill | 机械守卫 `AGENTS.md` 单源、薄指针 `CLAUDE.md`/`GEMINI.md` 与 OpenSpec 2.x skills |
| `test_zh_catalog_has_no_duplicate_keys` | AST 扫描 `i18n._ZH` 字典字面量 key | 防止 Python 字典重复 key 静默覆盖（如 `"(none)"` 变 `"（无参数）"`） |
| `test_run_with_splash_dumb_term_falls_back_to_tier_c` | `TERM=dumb` 且 `force_terminal=True` | 防止 dumb 终端误入 Rich Live 导致空输出，强制回退 Tier C |
| `test_camera_checkup.py`（ONVIF XML、扩展摄像头端口与 RTSP `OPTIONS`/HTTP 特征页验证、BLE 追踪器/摄像头信标检测、Wi-Fi 偷拍 AP、IEEE 802.3 LAA `is_random_mac`、`checkup` CLI `--no-ble`/`--no-gateway`） | 合成 ONVIF SOAP ProbeMatches XML、RTSP/HTTP 响应头与网页标题、`LANHost`/`BLEDevice`/`ScanResult` 样本与 monkeypatch `run_room_checkup` | 验证 ONVIF/RTSP/HTTP 容错解析、通用端口 `8000`/`8080`/`8899` 零误报守卫、BLE 追踪器与偷拍信标识别、LAA 随机 MAC 组播排除，以及 `diting checkup` 的 JSON/CLI/中文契约 |
| `test_gateway_audit.py`（UPnP IGD SSDP/XML/SOAP 端口映射枚举、NAT-PMP UDP 5351 解析、仅限局域网 URL 防 SSRF 守卫、DTD 拒绝、网关高危端口与 DNS NXDOMAIN 劫持评估） | 合成 SSDP 响应、UPnP IGD 描述 XML 与 `GetGenericPortMappingEntry` SOAP 载荷、NAT-PMP 二进制响应与离线 `run_gateway_audit` 桩 | 验证只读路由器/网关安全体检在畸形或公网地址输入下安全降级，并准确上报活跃端口映射、NAT-PMP、高危端口与 DNS 劫持 |
| `test_companion_sender.py::test_sink_sets_push_critical_only_for_critical_insights` 与 `relay/test/relay.test.js` | 高危（`evil_twin`）与常规（`band_steering`）insight 经过 `CompanionSink`/`RelayClient` 及 relay `buildPushPayload` | 确保仅 `severity == "critical"` 安全威胁下发 APNs `time-sensitive`，常规 insight 保持 `"active"` 不穿透专注模式 |
| `test_round1_reliability.py`（配对 TUI 启动、OUI 精度、WSD/XML 防护、8000 端口防误报、CLI JSON 错误契约、线程安全与 WS 退避） | 模拟已配对 `DitingApp`、常规厂商 OUI / WSD 打印机 / XXE 样本、多线程压力测试、HTTP 429 WS 握手与并发 flush | 回归守卫配对 TUI 启动崩溃、OUI/WSD 零误报、XML 实体炸弹防护、`FamiliarityStore` 线程安全、WS 指数退避、`_seen_ids` 过期回收与 CLI 契约 |
| `test_round2_reliability.py`（WS pong 存活超时、不断帧读取、HTTP 401/403 与外部解绑优雅收口、全 CLI（含 `analyze`/`troubleshoot`/`setup`/`update`/`capabilities`）未知选项与 `--json` 错误契约、混合时区时间戳解析/回放、Helper/BLE 权限与失败显式诊断） | 模拟半开与慢帧 WS 服务端、HTTP 401/403 拒绝、外部 `clear_state` 解绑、非法参数 CLI 调用、混排 naive/aware JSONL 日志与失败 Helper 桩 | 回归守卫休眠唤醒后 WS 半开挂死、外部解绑防复活 `.seq` 并优雅退出、全 CLI `--json` 错误一致性、混合时区零 `TypeError` 与蓝牙/Wi-Fi 失败清晰指引 |
| `test_tui_quit_reliability.py`（`run_daemon` 纯守护线程池不阻塞 `asyncio.run` 关闭、`RelayClient.close()` 与 `deadline_s` 即时中止 flush、`DitingApp.on_unmount` 零阻塞网络关闭与 `BLEPoller.stop()`、companion flush 防重入叠堆、黑洞 relay 下按 `q` 瞬退） | 阻塞 `threading.Event` 后台任务、黑洞/慢速 `RelayClient` transport 桩、已配对 `DitingApp` 真 `run_test()` + `asyncio.run()` 退出链路 | 回归守卫在 companion HTTPS、DNS 或 CoreWLAN 扫描卡死时按 `q` 仍能立即退回终端提示符 |
| Rosetta / Apple Silicon 架构与 helper 切片守卫（`test_install.py::test_install_script_prefers_arm64_under_rosetta`、`test_update.py::test_run_installer_escapes_rosetta_with_arch_arm64`、`test_helper.py::test_helper_argv_wraps_universal_binary_under_rosetta_only`） | 模拟 `uname`（`x86_64`）+ `sysctl`（`hw.optional.arm64=1`）、Rosetta `proc_translated=1` 桩与合成 universal2/thin Mach-O 头 | 防止 Apple Silicon 机器在 Rosetta 下升级时被困在 `x86_64` 或执行 universal2 helper 的 `x86_64` 切片而冲毁 `locationd` 的 `arm64` ad-hoc `CDHash` 授权 |
| BLE 误判与已连接重复行守卫（`test_ble_deep_identification.py::test_cid_zero_and_protocol_uuids_do_not_misattribute_vendors`、`::test_bose_member_uuid_overrides_colliding_cid`、`::test_compound_apple_continuity_prefers_airpods_and_keeps_device_class`、`::test_ephemeral_token_name_and_new_brand_patterns`、`::test_connected_same_name_merges_across_rssi_and_null_vendor_id`、`::test_ms_cdp_decodes_device_type_name`） | 合成 `cid=0x0000`、Bose `FEBE`+`0x0901`、`FE2C` Fast Pair、复合 `0x12`+`0x07` Continuity、25 位 Base64 令牌、已连接 `-39`/`-54 dBm` AirPods 与 MS CDP `0x09` | 消除 `Ericsson AB`/`Lucimed`/`Google LLC` 误标，修复复合帧覆盖 AirPods，识别随机 Base64 办公令牌，解码 Windows PC 型号并折叠已连接重复行 |
| `test_tui_analysis_i18n_v224.py`（Bonjour `by-host` 选中/查找/切换重置、`CompanionScreen` 卸载/并发/定时器清理、Wi-Fi 入网弹窗同步、6 GHz 频段与信道负载、CJK 显示列宽、`analysis` 截断 UTF-8/空 type/路由维度丢包/时区启发式/`--since` 继承 `session_meta`、中文 checkup/setup 完整翻译、`DITING_INSTALL_MIRROR=ghproxy` 与 `stream`/`capture` 全局参数透传） | 合成多服务 `BonjourDevice` 主机、无头 `DitingApp` + `CompanionScreen`、6 GHz `ScanResult`/`Connection`、中文遮蔽扫描与 CJK Bonjour 行、截断尾字节与 WAN 丢包 JSONL 日志、桩 `urllib`/`SessionStore` | 回归守卫 Bonjour `by-host` 交互一致性、弹窗与定时器生命周期安全、6 GHz 频段精度、CJK 对齐、离线分析容错、中文文案完整度及 CLI 全局参数转发 |
| `test_live_morning_qa_v225.py`（单条合并 `会话开始` 折叠、`EventsPanel` 时间戳升序重排、收紧 `_looks_like_rotating_id()` 与临时令牌熟悉度防护、`Apple Inc.` 统一合并、无 ARP 但 ICMP 可达网关保底与 `1 host` 单复数、`BLEDetailScreen` 中文类型、`LANDetailScreen` 法律后缀 `vendor_raw` 去重、`_ble_device_to_dict()` `device_class`/`battery_pct` + `SIBYL`/`Wuqi`/`Fitness Band`、`companion status --json`、`replay` `link_sample`/`scan_summary` 格式化与中文 `troubleshoot`/`analyze` 权限翻译） | 交错 `at_launch` BLE 事件、回溯时间戳 `EventsPanel` 插入、`BOE_d49e3b416bd9` 与 Base64 令牌、无 ARP 可达网关 `LANInventoryPoller`、`BLEDetailScreen`/`LANDetailScreen`、桩 `companion.state` 与中文 `troubleshoot`/`analyze` 渲染 | 回归守卫早间真机办公环境自测发现的全部 9 项 TUI、LAN、BLE、CLI 与中文化问题 |
| `test_ble_identification_v2.py`（AirPods Pro 3 `0x2720`、Apple Continuity TLV `0x1C`、HPE Aruba `0x011B` 解码器与 `Access Point` 分类、华为 `0xFDEE` 解码器与 Nearby 分类、三星 `0x0075` Continuity 解码器与 SmartTag 优先级、华米 Amazfit `5A310100` 穿戴分类、小米 HyperOS `FCC0`/`FDAA`/`FD2D`、Sony/Bose/Marshall/Sennheiser 音频、Garmin 穿戴、OPPO Nearby、畸形输入静默放弃安全、纯字母高大小写切换 Base64 临时令牌过滤、`Bowie`/`EDIFIER`/`Trackpad`/`的Mac` 名称规则） | 真机采集十六进制报文、截断/畸形载荷、纯字母 Base64 令牌与正常驼峰名称对照、`detect_advertisement()` 与 `decode_all()` | 回归守卫 BLE 识别 v2 解码器、保守字段提取原则及跨仓黄金测试向量一致性 |
| `test_camera_checkup.py`（分离离线 `4c001219` 与近场 `4c001202`/AirPods 复合帧区分、`FEAA` `0x40`/`0x41` Google FMDN 与 `FE2C` Fast Pair 区分、`classify_nxdomain_probe` Fake-IP 代理区分、TUI Bonjour 同主机厂商继承） | 合成离线/近场 Apple Continuity 报文、Google FMDN 与 Fast Pair 耳机、递增 `172.19.x.x` / `198.18.0.0/15` 与静态重定向 IP、同主机多服务 Bonjour 样本 | 消除真实办公环境下近场 Apple 设备、Fast Pair 耳机与本机 Fake-IP VPN 误报，并让同主机 SSH/HTTP Bonjour 行自动继承已知厂商 |
| `test_round2_reliability_and_sensing.py` 与 `test_tui_quit_reliability.py`（Textual 80×24 `Animator` 死锁根治、未命名 BLE AirTag/iPhone 聚簇隔离、`BLEPoller` 启动中停止子进程回收、小米 128 位 `FCC0`、Eddystone eTLM/哨兵值、Swift Pair ANSI 清洗、BTHome 扩展对象 ID、mDNS 带前缀主机名匹配、HTTP 特征词边界与 `FEEC`/`FE65`、IPv6 ULA Fake-IP、`troubleshoot --json` 英文稳定性与中文渲染、`capture start --json` 传感器报错、`checkup` 无延迟时仍展示 Fake-IP） | 合成 BLE 聚簇与解码报文、HTTP/IPv6 样本、中文 `troubleshoot`/`checkup`、非法 `capture start --sensors` 与慢启动 `BLEPoller` 桩 | 根除 CI 偶发退出超时卡死，并全面加固 TUI/CLI 生命周期、BLE/LAN/mDNS/网关探测精度及中文覆盖率 |
| `test_stage2_protocol_v4_and_parity.py`（Companion Protocol v4 清单/Schema/黄金向量、静默 v4 状态帧 `desktop_status`/`checkup_result`/`command_ack`、`lan_actions.py` 默认拒绝型单播 WoL 与当前 `/24` 端口扫描、`FamiliarityStore` 持久化别名与信任态、`OutageTracker`/`diting outages`） | v4 加密黄金信封、广播/组播/随机 MAC WoL 拦截、跨网段/公网 IP 端口扫描拦截、`0600` `outages.jsonl` 状态切换 | 守卫协议 v4 前向/后向兼容、局域网主动操作安全边界与断网历史持久化 |
| `test_stage3_daemon_and_menubar.py` 与 `test_helper.py::test_find_helper_prefers_diting_app_over_legacy_tianer_at_every_tier`（`diting daemon` `launchd` plist 生成/安装/卸载/状态/日志/运行、PID+`lstart` `daemon.lock` 活性校验与僵尸锁收敛、定位 TCC 未授权 `ssid=None` 下 `link_state="associated"` 与防假断网守卫、`DitingApp` `_daemon_active` 自动静默重复 companion 同步与断网文件写入、统一 `diting.app` 菜单栏包与旧版 `diting-tianer.app` 兼容回退） | 真实子进程 `daemon.lock` 与失效/复用 PID 锁对照、参数化 `ssid="HomeSentinel"` / `ssid=None` / `conn=None` `CaptureEngine` 状态、隔离 `DITING_LAUNCH_AGENTS_DIR` + 限时 `run_daemon_async`、守护进程在线时启动已配对 `DitingApp`、`diting.app` 与 `diting-tianer.app` 多级搜索优先级及 `MenuBarController.swift` `flock` + `diting-companion.json` 契约 | 防止守护进程与 TUI 同时运行时产生 companion 序号与断网日志重复写入冲突、定位权限遮蔽 SSID 时误报 `disassociated`、进程异常退出后残留假在线状态，以及菜单栏与 CLI 子进程实例竞争 |
| `test_v3_audit_convergence.py`（`CameraSessionDriver.tick()` 端到端在 `_lock` 外分发全部 5 项 v4 `CONTROL_COMMANDS`、`CaptureEngine`/`DitingApp` 接线 `checkup.run` 输出 `checkup_result` + 立即刷新的 `command_ack`、`LanSnapshotThrottle.force_next()` 与跨线程安全的 `LANInventoryPoller.force_now()`、`CaptureEngine.reconcile_companion()` 运行期热加载配对/换绑/解绑、`DesktopStatusThrottle` 状态变化立发 + 300s 稳态心跳 + 优雅退出 `online=False`、`diting daemon install/start` 动态场景保留与定位遮蔽下 `WPA2 Enterprise`/`gateway_mac` 场景识别、`fcntl.flock` `daemon.lock` 互斥与 `install_launch_agent` 接管后台进程、`FamiliarityStore.flush()` 跨进程文件锁合并、`summarize_outages` 重叠断网区间并集与断开清理、`lan_actions.py`/`LANDetailScreen` CIDR 感知默认拒绝校验、CLI `--days`/`--duration` 有限数校验、`HelperAppDelegate` 重复打开授权窗口与 `MenuBarController` 停机态清理契约、`conftest.py` `DITING_OUTAGE_LOG` 测试隔离） | 参数化验证全部 5 项 `CONTROL_COMMANDS` 在摄像头推流锁占用时仍不阻塞执行、运行中动态创建/轮换/删除 `diting-companion.json`、双实例并发写入 `FamiliarityStore`（别名/信任态/静默）、`wifi`+`router`+`wan` 重叠断网区间、`/22` 宽网段与 `allowed_subnet=None` 端口扫描、`nan`/`inf` CLI 参数、Swift 源码契约核验 | 为 v3 全面自检发现的全部问题（覆盖 CLI、TUI、Daemon、Menu Bar 与 Companion Protocol v4）建立针对性与同类全局回归防控网 |
| `test_v31_menubar_signing_weekly.py`（7×24 `weekly_report.build_weekly_report` 稳定性评分/评级与跨 `TZ=UTC` 时区保持、WAN 外网 vs 路由器网关 vs 本机 Wi-Fi 断网归因、7 天每日趋势桶与 `sparkline`、24 小时时段 `peak_issue_window` 抖动聚类、`FamiliarityStore` 新出现与未确认陌生设备驻留排行、`diting report [--days N] [--markdown] [--json]` 中英与有限 `--days` 校验、`diting companion pair/unpair --json`、60s 缓存的 `daemon-status.json` 与 v4 增量字段 `desktop_status.weekly_summary`、`resolve_sign_id.py` Developer ID 自动探测与 ad-hoc 降级、`notarize_macos.py` `notarytool`/`stapler` 公证校验与 `-1005` 瞬断重试、`helper/diting.entitlements` Hardened Runtime 权限声明、SwiftUI `MenuBarPopoverView` / `CIQRCodeGenerator` / Retina `25×18 pt` 状态栏图标契约，以及 POSIX `/bin/sh` `.command` 终端启动脚本真实执行与全仓 `exec VAR=val` 拦截守卫） | `TZ=UTC` 下合成跨多日 `OutageStore` + JSONL `latency_spike`/`loss_burst` + `FamiliarityStore` 数据、CLI `report` 与 `companion pair/unpair --json` 调用、`security find-identity`/`codesign` 与 `notarytool`/`stapler` 子进程桩、参数化 `/bin/sh` `.command` 真实执行（`holdOnExit` × 中英 × 含空格单引号路径）及全仓 `exec VAR=` 扫描 | 守卫跨时区与全六端的 7 天网络与陌生设备历史周报、Developer ID 签名公证升级免重授权能力、菜单栏免终端二维码原生配对体验，以及防止 `exec: DITING_LANG=en: not found` 的 `.command` 终端启动回归 |
| `test_tui_snapshot.py`（`scripts/tui_snapshot.py` 16 场景合成回归执行器、`--check` 断言失败非零退出码强制契约与 JSON 报告结构校验） | 合成场景下正常通过与刻意构造断言失败的回归运行 | 确保 TUI 视觉与文案快照断言一旦失败，CI 与 `make check` 必定以非零码阻断 |
| `test_homebrew_and_short_install.py`（`scripts/render_homebrew_cask.py` 确定性生成 `Casks/diting.rb` 与缺失/畸形 SHA-256 默认拒绝校验 + `ruby -c` 语法检查、`.github/workflows/release.yml` `HOMEBREW_TAP_TOKEN` 自动同步契约与已退役 GitHub Actions runner 镜像拦截（`macos-11`..`macos-14`、`ubuntu-18.04`..`20.04`）、`update.is_homebrew_install` `/Caskroom/diting/` 路径识别与 `diting update` / `--check` 中英 `brew upgrade --cask diting` 委派、`update.run_installer` `ccy.dev`/`ccy.pub` 官方短安装链接兜底，以及 `install.sh` `open -g -n` 菜单栏重启与 `start_daemon` 首次签名 XProtect 冷启动 `wait_s` 守卫） | 合成合法/缺失架构/畸形摘要的 `SHASUMS256.txt`、`.github/workflows/*.yml` `runs-on:` 静态扫描、模拟 `/opt/homebrew/Caskroom/diting/...` 软链可执行路径、桩 `brew` 与 `urllib` 回退链路、`install.sh` 与 `daemon.start_daemon` 契约校验 | 防止产出损坏的 Homebrew Cask 或因已下线 CI 镜像导致发版被取消、避免 Homebrew 安装用户执行 `diting update` 时在 `~/.local/share/diting` 装出双份副本、保障 `ccy.dev`/`ccy.pub` 短地址兜底可靠，并确保签名升级后菜单栏与守护进程稳定拉起 |
| `test_menubar_camera_and_daemon_sync.py`（`RelayClient.channel` 与 `CompanionSink.channel` 在已配对 `CaptureEngine` 启动时的通道标识保持、`ws_client.run_ws_session` `writer.wait_closed()` 与 `reconcile_companion()` / `command_poll_loop()` 任务取消超时上界、`CaptureEngine.prepare()` 消除首次 `daemon-status.json` 假 `disassociated` 闪烁、链路切换亚秒级响应式状态刷新、`_helper.CamStream.frames()` 在并发 `CamStream.close()` 下静默干净退出、全仓禁止无超时 `wait_closed()` 的 AST 静态防线，以及 `scripts/check_test_architecture.py` 分层测试目录门禁自测） | 已配对 `diting-companion.json` + `wait_closed()` 永久挂起的模拟 TLS `StreamWriter`、已连接 Wi-Fi 的 `run_daemon_async` 冷启动、多线程迭代中途关闭 `CamStream` 管道、合成损坏的测试目录输入 | 彻底杜绝已配对 `diting daemon` 在启动 `0.2s` 时死锁 `_status_publisher`（导致菜单栏永久停在「未连接 Wi-Fi」）并杀死 `CameraSessionDriver`（导致手机远程相机无法连接），消除关闭相机时的 `ValueError` 异常栈，并强制守护全仓分层测试体系完整性 |
| `helper/Tests/DitingMenuBarTests/MenuBarModelAndSnapshotTests.swift`（`swift test` L1：`readLiveMenuSnapshot` 在守护停止/冷启动预热/状态过期/正常运行四种状态下融合 `daemon-status.json` 与进程内 `LiveRadioSnapshot`、`CheckupReportSnapshot.parse` 四维摄像头/热点/追踪器/路由器网关审计解析与摘要生成、`WeeklySummarySnapshot.parse`、`buildDitingPairingURI`、Retina `makeDitingStatusBarIcon` 状态点规则，以及 `AppEntry` GUI/CLI 参数分流校验） | 隔离临时 `DITING_STATE_DIR` / `DITING_CONFIG_DIR`（新鲜与过期 `daemon-status.json`、`diting-companion.json`）、注入 `LiveRadioSnapshot`（`"Meituan"`、`-56 dBm`）、全绿与多风险项 `diting checkup --json` 载荷 | 确保只要本机实际连着 Wi-Fi，菜单栏在任何守护生命周期阶段都能立即显示真实连接而绝不卡在「未连接 Wi-Fi」，并在原生 Swift 层验证四维体检模型与图标绘制 |
| `helper/Tests/DitingMenuBarTests/MenuBarLayoutAndTruncationTests.swift`（`swift test` L2：真实 AppKit `NSHostingView` + 离屏 `NSWindow` 对 `MenuBarPopoverView` 在中英双语 × 10 种状态——未运行、正常关联、超长 SSID、定位受限、未关联、展开配对码、体检扫描中、体检全绿、体检发现多类风险、错误提示——下的排版零截断与像素差分测试） | 遍历布局后 `NSHostingView` 子树内所有 `NSTextField` 校验固有宽度与省略号截断 + `408 pt` 固定宽度下 PNG 位图差分对比 | 从机制上拦截按钮文案截断（防止 `"Auto-start"` 被挤成 `"Auto-st…"` 在中英文任一模式下复发），验证展开配对或内联体检抽屉时宽度恒定且高度向下自然生长，并证明每项关键指标确实被绘制到屏幕上 |
| `helper/Tests/DitingMenuBarTests/MenuBarControllerIntegrationTests.swift`（`swift test` L3：`DirectoryFileWatcher` `kqueue` 目录监听在原子 `os.replace` 写盘下的毫秒级合并唤醒与 `0o700` 权限创建，以及 `MenuBarViewModel` 配合模拟 `DITING_CLI_BIN` 完成并发可取消内联隐私体检 JSON 执行不弹终端、>64 KiB 双管道并发排空与看门狗超时、扫码配对/解绑、远程相机开关与守护/开机自启控制闭环） | 隔离临时状态/配置目录 + 记录调用参数、输出 >64 KiB 双流或模拟慢速可取消/超时的可执行桩 `diting` 脚本 | 证明 `daemon-status.json` 原子替换可在 `< 300 ms` 内唤醒菜单栏刷新，证明并发 CLI 调用绝不因 >64 KiB 管道满死锁或阻塞其他按钮，并证明体检中途点击「取消」/ `xmark` 可立即终止子进程并恢复 `.transient` 浮窗行为 |
| `test_round1_scoring_daemon_checkup.py`（BSD `/sbin/ping` `-n -c 1 -i 0.1 -W 1000 -t 1` 与 `/sbin/ping6 -n -c 1 -i 0.1` 参数及 `_tcp_probe_once` `>1.25x` 线程调度延迟丢弃、`OutageTracker` 拓扑级 WAN 正常时网关 ICMP CoPP 限流抑制与盒盖休眠/进程挂起重置 + `12s` 唤醒宽限期、按监测天数归一化且按时长加权并剔除重叠 `loss_burst` 双重扣分的 `weekly_report` 评分校准 + 真实观测区间 `daily_scores` + 真实扁平 `FamiliarityStore.flush()` 兼容、`<50 ms` 瞬时抢占 `daemon.lock` + `"warming_up": true` 冷启动与单实例 `MacOSWiFiBackend` 复用 + `ProcessType=Standard` + `start_daemon` 快速失败与 `install_launch_agent` 就绪轮询、`camera_checkup` 接入 `BonjourPoller` 与排除 AirPlay/RAOP 554 端口及 `Tapo P110` 智能插座误报、`DesktopStatusThrottle` `<2s` 首次 RTT 推送 + `CompanionSink` 按批落盘 `.seq` + 活跃空闲 `ble_devices=[]` 远程体检、`diting.app` 中英文文案统一、`analyze`/`troubleshoot` 回退读取 `daemon-events.jsonl`、异步加载 `WeeklyReportScreen`，以及 Homebrew Cask `launchctl` 声明与升级后守护/菜单栏恢复） | 合成 ping/socket 时钟、CoPP 限流与盒盖休眠跳变 `OutageTracker` 时间线、`99.893%` 高可用微闪断与真实多故障 `build_weekly_report` 评分矩阵、真实 `FamiliarityStore.flush()` 落盘文件、快速失败守护子进程、`Server: AirTunes` 与 `Tapo P110`/`Tapo C200` 局域网夹具、`CompanionSink` 批量写盘计数，以及隔离 CLI/TUI 运行 | 彻底根除 `99.893% 可用率却得 43/100 [D]` 的五环误判链，修复真实 `FamiliarityStore` 设备统计全零问题，保证 XProtect 冷启动下菜单栏与 CLI 即时感知守护进程在线，消除 AirPlay 音箱/电视与 Tapo 插座摄像头误报，移除 UI 线程逐事件 `.seq` `fsync()` 卡顿，并收口全端 `diting.app` 指引与升级恢复体验 |
| `test_outage_and_weekly_core.py`（跨午夜断网记录在 `build_weekly_report` 每日趋势桶中的精确拆分与当日截断权重、跨越窗口起点的 `OutageStore.read_recent(ended >= cutoff)` 保留、`>2 MiB` 超大 JSONL 尾部截断下保留文件头 `earliest_utc` + UTF-8 多字节边界自愈 + `.jsonl.1` 轮转日志合并、`OutageTracker` NTP 时间回拨安全、IANA `America/Los_Angeles` 23h/25h 夏令时跨日分桶，以及 `diting outages` CLI 人类/JSON/异常分支） | 跨零点 `23:30 -> 02:30` 与跨 7 天窗口边界的 `OutageRecord`、`2.3 MiB` 含中文多字节 JSONL + `.jsonl.1`、模拟 NTP 回拨时钟、`ZoneInfo("America/Los_Angeles")` 夏令时切换时间线与隔离 `outages_cmd` 调用 | 修复跨午夜断网在次日趋势桶丢失与跨窗口起点断网漏算缺陷，全面锁死 7 天稳定性算法、日志尾部读取、夏令时与 `diting outages` CLI 契约 |
| `test_capture_lan_threats_core.py`（`CaptureEngine._fire_network_change` 触发 `BonjourPoller.reset_network()` + 冷却清零 + `ThreatEngine` `follows_you` 活跃 BLE 交接、`lan_actions.quick_ping` 与 `lan._ping_one` 强制 `-n` 消除反向 DNS 阻塞 + 部分丢包/超时处理、`scan_common_ports` 拒绝 `.0`/`.255`/CGNAT、`LANInventoryPoller` 同 IP 换 MAC / 网关 ARP 接管旧条目驱逐、`ThreatEngine` 对 CoreWLAN `"Enterprise"`/`"Personal"`/`"OWE"` → `"Open"` 安全降级告警识别与 `4096` 上限活跃追踪器保留、`SilenceClock` 淘汰，以及 `cli/daemon_cmd.py` + `cli/sensors_cmd.py` 状态与错误分支） | 带 `BonjourPoller` 桩的 `CaptureEngine` 网关切换、模拟 `/sbin/ping` 参数/超时桩、同 IP 新旧 MAC ARP 交替、参数化 CoreWLAN 加密模式降级矩阵与隔离 `daemon_cmd`/`sensors_cmd` CLI 运行 | 根除无头守护切网残留旧 mDNS 记录、`ping` 反向 DNS 卡顿、同 IP 双主机/双网关并存以及 CoreWLAN 企业网/个人网/OWE 安全降级漏报 |
| `test_gateway_and_checkup_sockets.py`（真实 `127.0.0.1` 回环套接字集成测试：UPnP IGD SSDP + HTTP 设备描述 XML + SOAP `GetGenericPortMappingEntry` 端口映射枚举、RFC 6886 UDP NAT-PMP 公网地址探测、网关高危管理端口 TCP 扫描，以及 `camera_checkup` RTSP `OPTIONS` 摄像头 vs AirPlay 横幅区分 + HTTP `401 WWW-Authenticate` 摄像头认证域识别 + 静默慢速连接超时收敛） | 绑定 `127.0.0.1` 随机端口的真实 asyncio TCP/UDP 服务端（UPnP SSDP/XML/SOAP、NAT-PMP 二进制应答、RTSP `OPTIONS`、HTTP `401 Digest realm="Hikvision"` 与无响应慢速连接） | 在零网络 I/O Mock 下验证 `gateway_audit.py` 与 `camera_checkup.py` 的真实报文收发、超时裁剪与资源关闭 |
| `test_companion_and_ble_core.py`（RFC 6455 16 位与 64 位扩展长度帧、`>2 MiB` 超大帧拒绝、孤立 `OP_CONT` 拒绝、分片中途穿插 `OP_PING` 保序重组、错误 `Sec-WebSocket-Accept` 握手拒绝、`.seq` 损坏/旧通道恢复、`daemon.start_daemon` 自动刷新旧版 `ProcessType=Background` LaunchAgent plist + 损坏锁/状态文件与 UTF-8 截断日志尾部读取、`BLEPoller` 已连接↔广播状态切换，以及全部 `@register` BLE 解码器截断/畸形报文零异常不变量） | 本地 RFC 6455 扩展帧/穿插 Ping/超限服务端、损坏 `.seq`/`daemon.lock`/旧版 `dev.ccy.diting.daemon.plist`、已连接与广播交错 BLE 流，以及遍历全部注册 BLE 解码器的 0..32 字节截断负载 | 加固 WebSocket 底层帧协议、协同序号崩溃恢复、跨版本升级 LaunchAgent 配置自愈以及全量 BLE 解码器绝对不抛异常契约 |
| `test_video_wss_abr_and_weekly_calibration.py`（`RelayClient` 持久 `HTTPSConnection` Keep-Alive 连接复用 + 双通道优先队列优先排空 `command_ack`/`desktop_status`/`lan_snapshot` 并原地合并旧状态快照、`PushPolicy` 匿名低显著度 BLE 中继限流、全双工 `ws_client` + `CompanionSink` 直接通过 WebSocket 收发 `{kind: "command"}` 与排空同步 `{kind: "media"}` 并支持 HTTP 兜底 + 双发 `cmd_id` 幂等去重 + `command_poll_loop` 在 HTTP 慢轮询卡顿下零阻塞分发 WS 指令、`CameraSessionDriver` 单槽最新帧邮箱丢弃中间旧帧 + `0.20s` 轻量首帧直出 + `camera.keepalive` 自愈拉起 + `>1.1s` 闭环 ABR 自动降档 `480x270` + `CamStream` 并发 `close()` 零 `ValueError: I/O operation on closed file`、`OutageTracker` 单包 WAN 抖动下的网关 CoPP 抑制容错、`build_weekly_report` 孤立 `<30s` 网关 CoPP 过滤 + 多日总分 `score >= min(daily_scores)` 凸性一致性 + `vn:`/本机名/`06000109` 清洗、`familiarity_key` 排除 Microsoft `0x0006` / Samsung `0x0075` / 全零旋转载荷与 `is_self`/`is_gateway`/已连接蓝牙外设默认 `"confirmed"`，以及菜单栏升级 `menubar.lock` 释放守卫） | 本地 HTTP/1.1 Keep-Alive 与 RFC 6455 全双工 WebSocket 回环服务端、HTTP `/command` 慢响应卡顿与实时 WS `camera.start` 并发夹具、慢速上行多帧 `CamStream` 生成器、并发关闭管道竞态夹具、复现线上 `37` 次企业网关 CoPP 限流 + `[59, 81]` 双日样本，以及 Microsoft CDP / 全零 / 已连接 BLE 旋转广播夹具 | 根除每帧冷 TLS 超时、跨境 HTTP `/command` 慢轮询对实时 WS 指令的 10–14s 队头阻塞、双发 `cmd_id` 重复执行、969 条 BLE 队头阻塞、`CamStream` 关流异常、升级后旧版菜单栏进程残留，以及 `99.89% 可用率得 40/100 [F]` 与 `+3381 BLE` 旋转信标膨胀缺陷 |
| `test_commute_menubar_scene_and_hygiene.py`（`MacOSWiFiBackend.get_connection` 空闲 AWDL 信道与定位受限真实关联区分、无默认路由时 `LatencyPoller` 立即停探 + `OutageTracker.observe_network_change` 切网断网隔离 + `>15s` DarkWake/未探测空窗截断 + `had_overlapping_wan_outage` 共现故障保留 + `build_weekly_report` `>300s` 孤立网关 `loss_burst` 过滤、配套 `dev.ccy.diting.menubar.plist` Aqua 登录自启安装/交互式安全关闭/Cask 渲染、未锁死 `scene` 在 `office` → `home` 切网时跨 `CaptureEngine`/`daemon`/`DitingApp` 动态重评估、`FamiliarityStore` 排除 Aruba/小米/华为/荣耀/OPPO/`0xFFFF`/稀疏全零旋转 BLE 载荷 + 旧版十六进制膨胀自愈清理 + BLE 分类型配额 + 脏标记 `flush()` + `0o600` `.lock` + 局域网主机名/场景/随机私有 MAC 周报富化、`daemon.{out,err}.log` `0o600` 原地复制截断轮转保持打开文件句柄 + `MallocStackLogging*` 环境变量剥离、`CaptureEngine` 传感器消费者异常隔离自愈，以及慢速 `checkup.run`/`lan.port_scan` 异步线程池卸载不阻塞 `camera.stop`） | 模拟 45 分钟公司→通勤→家庭切网时间线（`11.10.128.1` → `router_ip=None` AWDL 信道 → `192.168.124.1`）、保持打开 FD 的复制截断日志轮转、4,900 条遗留 `diting-familiarity.json` 样本、慢速 `checkup.run` 与 `camera.stop` 并发夹具及 Swift/Relay 测试 | 根除 45 分钟通勤路途产生的 `2706s` 假路由器断网（`40/100 [F]`），恢复 macOS 重启后菜单栏自动拉起且交互关闭自启不误杀当前菜单栏，到家自动将场景从 `office` 切回 `home`，自动清理 `1.26 MB` 蓝牙熟悉度膨胀与菜单栏常亮橙点误报，以 `0o600` 轮转守护日志且不脱离 `launchd` 句柄，并确保远程慢体检期间 `camera.stop` 毫秒级响应 |
| `test_menubar_actionability_peer_id_and_history.py`（端到端加密 `companion.hello` 与 `_client` 移动设备身份写入 `0o600` `diting-companion.peers.json` + `diting companion status` `peers`/`awaiting_peer` 展示与解绑/换码自动清理、`0o600` `daemon-inventory.json` 实时盘点持久化与 `<30s` 守护热缓存融合进 `camera_checkup` + 家庭当前子网未确认设备精确收敛、`diting devices` `list`/`trust`/`flag`/`reset`/`trust-active` CLI 闭环管理、`history_log.py` 与 `diting history` 融合 `OutageStore` + `daemon-events.jsonl` 的按类/时段/关键词/Markdown/JSON 历史活动引擎 + `diting outages` `--raw` 过滤口径对齐，以及 `DitingApp` 启动从守护历史日志预填充 `EventRing`） | 密封 `companion.hello` 指令信封、跨子网遗留 `diting-familiarity.json` + 新鲜 `daemon-inventory.json` 夹具、多分类断网与守护事件 JSONL 时间线、中英文 CLI 调用与无头 `DitingApp` 挂载测试 | 将菜单栏/CLI/TUI 所有只读告警与计数升级为可下钻、带处置指引的闭环工作流，在不向盲中继泄露明文的前提下展示已配对手机型号与版本号，修复体检热蓝牙/局域网覆盖与家庭未确认子网口径，并打通全桌面端的统一历史活动日志 |
| `test_calm_ux_and_notification_controls.py`（共享 `0o600` `NotificationPrefsStore` `important`/`threats_only`/`all`/`off` 四档策略 + 暂停/免打扰/冷却/分类开关跨 `_watchdog` 与 `PushPolicy` 统一过滤、`diting notify` CLI 中英文与 `--json`、密封 `notifications.configure` 指令 + `desktop_status.notification_prefs` 同步、`camera_session` 静默审计与双频 WPA3/WPA2 `security_downgrade` / 已确认 `evil_twin` / 三地点 `follows_you` 防误报、笔记本通勤 `>300s` `wifi` `disassociated` 断网过滤、`history_log.py` `first_time` 枚举与 `network`/`security` 分类纠偏 + 单包延迟毛刺折叠与人话下一步建议、`i18n` macOS `AppleLanguages` 自动识别 + `launchd` `DITING_LANG` 持久化与无损开关登录自启、`CaptureEngine` 守护锁让权、体检已知自家摄像头区分与路由器 Telnet 修复建议，以及 `scripts/check_calm_ux.py` 机械门禁） | 隔离 `DITING_CONFIG_DIR`/`DITING_STATE_DIR` 配置库、密封 `notifications.configure` 信封、真实 20 小时家庭+通勤断网与守护事件日志样本、双频路由与已确认海康摄像头夹具，以及模拟违规的 Swift/Python UI 与文案输入 | 彻底根除桌面与手机通知轰炸并打通全链路可调控制，修复跨场景通勤误判 `59 D` 假 Wi-Fi 断网与中文系统下 `launchd` 英文分裂，消除历史日志原始枚举码与终端指令泄漏，并在 CI 中机械守护克制单色层级与清晰的人话处置闭环 |
| `test_human_notifications_and_place_breadcrumbs.py`（`_watchdog.py`、`insights.py`、`companion/push_summary.py` 与 `relay/src/apns.js` 中英人话通知标题/副标题/正文与推送摘要——零裸探针/主机 IPv4、零 BSSID 十六进制、零未翻译 `evil twin`/`deauth`/`抖动` 黑话；结构化 `--subtitle` + `--user-info` 菜单栏抽屉深链路由载荷与 `CaptureEngine` `lan_host_seen` 通知接线；`EventLogger` 增量携带 `alias`/`device_class`/`upnp_friendly_name`/`trust_key`；`ThreatEngine` `follows_you` 有序 `places` 场所轨迹与可信任 BLE 键；以及参数化全类通知防裸 IP/黑话回归守卫） | 参数化中英文事件与洞察矩阵（`wan`/`router` `223.5.5.5`/`192.168.1.1`、无主机名随机 MAC 新设备、冗长公司后缀、BSSID `rf_stir`/`roam`、跨 `Home-5G → Cafe-WiFi → Office-5G` 多场所随行 BLE）、`EventLogger` + `FamiliarityStore` 别名/类型夹具与 `_macos_notify` 子进程参数断言 | 确保每一条桌面弹窗、远程推送摘要与中继兜底文案直白可懂且不泄漏裸探针 IP，点击 macOS 通知直达对应菜单栏抽屉，并为跨场所随行告警提供有序途经场所轨迹与一键忽略信任键 |

---

## 9. 后续 / 推迟项

仅保留无状态 CI 之外的真实物理硬件边界：

- **可选真机 CoreWLAN & CoreBluetooth 硬件测试（`--live`）**：在连接无线网卡与蓝牙的物理 Mac 上直连测试 `MacOSWiFiBackend.get_connection()` 与真实射频扫描（无硬件 CI 跳过；发版前按 `docs/zh/RELEASE.md` 执行 `scripts/tui_snapshot.py --mode explore` 与真机冒烟验证）。
- **实体 iPhone APNs Notification Service Extension 生产推送链路**：NSE 加解密算法（`SecretBoxCrypto.swift`）与 Cloudflare `workerd` 多设备 APNs 扇出均已在 CI 自动化覆盖，Apple 生产推送网关到配对 iPhone 真机的端到端通知送达仍作为发版期 `M` 层真机冒烟项。
