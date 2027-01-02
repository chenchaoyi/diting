// Structured SwiftUI Menu Bar Popover (`diting.app`).
//
// Benchmark: `gtmux` native macOS popover hierarchy (header + status pills +
// structured instrument sections + inline native QR pairing + inline privacy &
// router checkup drawer + pinned footer) expressed in `diting`'s dark
// RF-instrument palette (`colors_and_type.css`): `#161618` canvas, `#111113`
// readout cells, `#FEA62B` brand orange accents, monospaced measurement
// typography, symmetrical 4pt spacing grid, zero emoji.

import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins
import Foundation
import Metal
import SwiftUI

// MARK: - Design Tokens

enum DitingPopoverTheme {
    static let popoverWidth: CGFloat = 408

    static let bgCanvas = Color(sRGBLinear: 0x16, 0x16, 0x18)
    static let bgPanel = Color(sRGBLinear: 0x11, 0x11, 0x13)
    static let bgElevated = Color(sRGBLinear: 0x20, 0x20, 0x24)
    static let bgHover = Color(sRGBLinear: 0x2B, 0x2B, 0x31)

    static let fgPrimary = Color(sRGBLinear: 0xEB, 0xEB, 0xED)
    static let fgSecondary = Color(sRGBLinear: 0xB6, 0xB8, 0xBE)
    static let fgTertiary = Color(sRGBLinear: 0x86, 0x89, 0x92)

    static let brandOrange = Color(sRGBLinear: 0xFE, 0xA6, 0x2B)
    static let okGreen = Color(sRGBLinear: 0x98, 0xE0, 0x24)
    static let infoCyan = Color(sRGBLinear: 0x58, 0xD1, 0xEB)
    static let alertRed = Color(sRGBLinear: 0xF4, 0x00, 0x5F)
    static let divider = Color.white.opacity(0.09)
}

private extension Color {
    init(sRGBLinear r: Int, _ g: Int, _ b: Int, opacity: Double = 1.0) {
        self.init(
            .sRGB,
            red: Double(r) / 255.0,
            green: Double(g) / 255.0,
            blue: Double(b) / 255.0,
            opacity: opacity
        )
    }
}

/// Translate structured English `diting checkup --json` finding reasons into Chinese
/// when `zh == true` while preserving stable English JSON contracts on the wire.
func localizeCheckupReason(_ raw: String, zh: Bool) -> String {
    guard zh else { return raw }
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty else { return raw }

    let exact: [String: String] = [
        "ONVIF WS-Discovery (NetworkVideoTransmitter)": "ONVIF 设备发现（网络视频发射器）",
        "Bonjour camera/stream service": "Bonjour 摄像头 / 视频流服务",
        "Apple Find My / AirTag offline beacon (0x004C type 0x12)": "Apple Find My / AirTag 离线追踪信标（0x004C 类型 0x12）",
        "Samsung SmartTag tracker service (FD5A)": "Samsung SmartTag 追踪器服务（FD5A）",
        "Tile tracker service (FEED)": "Tile 追踪器服务（FEED）",
        "Tile tracker service (FEEC)": "Tile 追踪器服务（FEEC）",
        "Chipolo tracker service (FE33)": "Chipolo 追踪器服务（FE33）",
        "Chipolo tracker service (FE65)": "Chipolo 追踪器服务（FE65）",
        "Google Find My Device tracker (FEAA)": "Google Find My Device 追踪器信标（FEAA）",
        "Apple Find My service (FD44)": "Apple Find My 追踪器服务（FD44）",
        "UPnP IGD enabled on router (0 active port mappings)": "路由器已开启 UPnP IGD（当前 0 条活跃端口映射）",
        "NAT-PMP enabled on gateway (UDP 5351)": "网关已开启 NAT-PMP 自动端口映射（UDP 5351）",
        "Gateway security exposure detected": "检测到路由器网关安全暴露风险",
        "Direct spy-camera AP SSID prefix": "命中偷拍摄像头直连热点前缀",
        "Separated Apple Find My 0x12 tracker": "分离状态的 Apple Find My 0x12 追踪信标",
        "Separated Apple Find My 0x12 beacon": "分离状态的 Apple Find My 0x12 追踪信标",
        "Open RTSP port 554 and ONVIF responder": "开放 RTSP 554 端口且响应 ONVIF 协议",
    ]
    if let hit = exact[trimmed] {
        return hit
    }

    func extractParen(_ prefix: String) -> String? {
        guard trimmed.hasPrefix(prefix), trimmed.hasSuffix(")") else { return nil }
        return String(trimmed.dropFirst(prefix.count).dropLast())
    }

    if let d = extractParen("ONVIF WS-Discovery (") { return "ONVIF 设备发现（\(d)）" }
    if let d = extractParen("RTSP OPTIONS confirmed (") { return "RTSP OPTIONS 协议确认（\(d)）" }
    if let d = extractParen("HTTP camera banner (") { return "HTTP 摄像头特征页（\(d)）" }
    if let d = extractParen("camera vendor OUI (") { return "摄像头厂商 OUI（\(d)）" }
    if let d = extractParen("UPnP camera signature (") { return "UPnP 摄像头特征（\(d)）" }
    if let d = extractParen("camera hostname/Bonjour clue (") { return "摄像头主机名 / Bonjour 线索（\(d)）" }
    if let d = extractParen("matches spy-camera AP pattern (") { return "命中可疑直连摄像头热点特征（\(d)）" }
    if let d = extractParen("BLE tracker signature (") { return "蓝牙追踪器特征（\(d)）" }
    if let d = extractParen("BLE name matches spy-camera pattern (") { return "蓝牙名称命中偷拍摄像头特征（\(d)）" }
    if let d = extractParen("DNS NXDOMAIN hijacking detected (") { return "检测到 DNS NXDOMAIN 劫持（\(d)）" }
    if let d = extractParen("hidden SSID at very close range (") { return "极近距离隐藏 SSID 热点（\(d)）" }

    if trimmed.hasPrefix("camera ports open: ") {
        let ports = String(trimmed.dropFirst("camera ports open: ".count))
        return "开放摄像头端口：\(ports)"
    }
    if trimmed.hasPrefix("risky gateway ports open: ") {
        let ports = String(trimmed.dropFirst("risky gateway ports open: ".count))
        return "网关开放高危端口：\(ports)"
    }
    if trimmed.hasPrefix("UPnP IGD has "), trimmed.hasSuffix(" active port-forwarding rule(s)") {
        let mid = trimmed
            .dropFirst("UPnP IGD has ".count)
            .dropLast(" active port-forwarding rule(s)".count)
        return "UPnP IGD 存在 \(mid) 条生效的端口映射规则"
    }
    if trimmed.hasPrefix("Open RTSP ") {
        let rest = String(trimmed.dropFirst("Open ".count))
        return "开放 \(rest) 端口"
    }
    if trimmed.hasPrefix("Direct spy-camera SSID prefix ") {
        let pfx = String(trimmed.dropFirst("Direct spy-camera SSID prefix ".count))
        return "命中可疑摄像头热点前缀 \(pfx)"
    }
    if trimmed.hasSuffix(" OUI") {
        let vendor = String(trimmed.dropLast(" OUI".count))
        return "摄像头厂商 OUI（\(vendor)）"
    }
    if trimmed.hasPrefix("Telnet "), trimmed.hasSuffix(" open") {
        let mid = trimmed.dropFirst("Telnet ".count).dropLast(" open".count)
        return "网关开放高危 Telnet 端口（\(mid)）"
    }
    if trimmed.hasPrefix("Router Telnet "), trimmed.hasSuffix(" exposed") {
        let mid = trimmed.dropFirst("Router ".count).dropLast(" exposed".count)
        return "路由器暴露高危管理端口（\(mid)）"
    }
    if trimmed.hasPrefix("UPnP port "), trimmed.hasSuffix(" forwarded") {
        let mid = trimmed.dropFirst("UPnP port ".count).dropLast(" forwarded".count)
        return "UPnP 已转发端口 \(mid)"
    }
    return trimmed
}

func formatWeeklyDwellShort(_ seconds: Double) -> String {
    let s = max(0.0, seconds)
    if s >= 3600.0 {
        return String(format: "%.1fh", s / 3600.0)
    }
    if s >= 60.0 {
        return String(format: "%.0fm", s / 60.0)
    }
    return String(format: "%.0fs", s)
}

/// Strictly validate that `raw` is a private RFC 1918 unicast router IPv4 address
/// (`10.0.0.0/8`, `172.16.0.0/12`, or `192.168.0.0/16`) before offering `http://<ip>/`.
func isPrivateRouterIPv4(_ raw: String?) -> Bool {
    guard let s = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty else {
        return false
    }
    let parts = s.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 4 else { return false }
    var octets: [Int] = []
    for p in parts {
        guard !p.isEmpty, p.allSatisfy(\.isNumber), let v = Int(p), (0...255).contains(v) else {
            return false
        }
        octets.append(v)
    }
    if octets[3] == 0 || octets[3] == 255 {
        return false
    }
    if octets[0] == 10 { return true }
    if octets[0] == 172 && (16...31).contains(octets[1]) { return true }
    if octets[0] == 192 && octets[1] == 168 { return true }
    return false
}

func formatRelativeAgeShort(_ iso: String, zh: Bool, nowEpoch: Double = Date().timeIntervalSince1970) -> String? {
    guard let ts = parseISO8601EpochSeconds(iso) else { return nil }
    let delta = max(0.0, nowEpoch - ts)
    if delta < 60.0 {
        return zh ? "刚刚" : "just now"
    }
    if delta < 3600.0 {
        let m = max(1, Int(delta / 60.0))
        return zh ? "\(m)分钟前" : "\(m)m ago"
    }
    if delta < 86400.0 {
        let h = max(1, Int(delta / 3600.0))
        return zh ? "\(h)小时前" : "\(h)h ago"
    }
    let d = max(1, Int(delta / 86400.0))
    return zh ? "\(d)天前" : "\(d)d ago"
}

// MARK: - Snapshot, Weekly Summary, Peer Identity, Devices, History & Checkup Models

struct CompanionPeerItem: Equatable, Identifiable {
    var peerId: String
    var deviceName: String? = nil
    var deviceModel: String? = nil
    var platform: String? = nil
    var osVersion: String? = nil
    var appVersion: String? = nil
    var firstSeen: String = ""
    var lastSeen: String = ""

    var id: String { peerId }

    func primaryDisplayName(zh: Bool) -> String {
        let name = deviceName?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let model = deviceModel?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let genericNames: Set<String> = ["iphone", "ipad", "android", "mobile", "diting-mobile"]
        if !name.isEmpty && !genericNames.contains(name.lowercased()) {
            return name
        }
        if !model.isEmpty {
            return model
        }
        if !name.isEmpty {
            return name
        }
        return zh ? "已绑定手机" : "Paired Phone"
    }

    func compactVersionBadge() -> String? {
        guard let rawVer = appVersion?.trimmingCharacters(in: .whitespacesAndNewlines),
              !rawVer.isEmpty else {
            return nil
        }
        // Strip `+build` suffix for compact Menu Bar subtitle (`0.9.3+35` -> `v0.9.3`).
        let short = rawVer.split(separator: "+", maxSplits: 1).first.map(String.init) ?? rawVer
        return short.hasPrefix("v") ? short : "v\(short)"
    }

    func detailLine(zh: Bool, nowEpoch: Double = Date().timeIntervalSince1970) -> String {
        var parts: [String] = []
        if let model = deviceModel?.trimmingCharacters(in: .whitespacesAndNewlines),
           !model.isEmpty,
           model != primaryDisplayName(zh: zh) {
            parts.append(model)
        }
        let plat = platform?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let osVer = osVersion?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !plat.isEmpty && !osVer.isEmpty {
            parts.append("\(plat) \(osVer)")
        } else if !plat.isEmpty {
            parts.append(plat)
        }
        if let v = compactVersionBadge() {
            parts.append(v)
        }
        if let age = formatRelativeAgeShort(lastSeen, zh: zh, nowEpoch: nowEpoch) {
            parts.append(age)
        }
        return parts.joined(separator: " · ")
    }

    static func parseList(_ data: Data, expectedChannel: String? = nil) -> [CompanionPeerItem] {
        guard let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let arr = obj["peers"] as? [[String: Any]] else {
            return []
        }
        if let expectedChannel, !expectedChannel.isEmpty,
           let docChan = obj["channel"] as? String, !docChan.isEmpty,
           docChan != expectedChannel {
            return []
        }
        return arr.compactMap { raw in
            guard let pid = (raw["peer_id"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
                  !pid.isEmpty else {
                return nil
            }
            return CompanionPeerItem(
                peerId: pid,
                deviceName: raw["device_name"] as? String,
                deviceModel: raw["device_model"] as? String,
                platform: raw["platform"] as? String,
                osVersion: raw["os_version"] as? String,
                appVersion: raw["app_version"] as? String,
                firstSeen: (raw["first_seen"] as? String) ?? "",
                lastSeen: (raw["last_seen"] as? String) ?? ""
            )
        }
    }
}

struct WeeklyDailyBucketItem: Equatable, Identifiable {
    var date: String
    var score: Int?
    var outages: Int = 0
    var downtimeS: Double = 0.0
    var spikes: Int = 0
    var monitored: Bool = true

    var id: String { date }
}

struct WeeklyDeviceDwellItem: Equatable, Identifiable {
    var id: String
    var kind: String
    var alias: String?
    var vendor: String?
    var trustState: String
    var daysSeen: Int
    var dwellEwmaS: Double
    var rawId: String? = nil
    var label: String? = nil
    var lastIp: String? = nil
    var activeNow: Bool = false
}

struct WeeklySummarySnapshot: Equatable {
    var days: Double = 7.0
    var score: Int = 100
    var grade: String = "A"
    var uptimePct: Double = 100.0
    var outageCount: Int = 0
    var totalDowntimeS: Double = 0.0
    var wanOutages: Int = 0
    var routerOutages: Int = 0
    var wifiOutages: Int = 0
    var latencySpikes: Int = 0
    var roams: Int = 0
    var peakIssueWindow: String? = nil
    var sparkline: String = ""
    var dailyScores: [Int] = []
    var dailyBuckets: [WeeklyDailyBucketItem] = []
    var newLanCount: Int = 0
    var newBleCount: Int = 0
    var unconfirmedLanCount: Int = 0
    var activeUnconfirmedLanCount: Int = 0
    var topUnconfirmed: [WeeklyDeviceDwellItem] = []

    static func parse(_ raw: [String: Any]?) -> WeeklySummarySnapshot? {
        guard let raw else { return nil }
        var w = WeeklySummarySnapshot()
        if let d = raw["days"] as? Double { w.days = d }
        else if let di = raw["days"] as? Int { w.days = Double(di) }
        if let s = raw["score"] as? Int { w.score = max(0, min(100, s)) }
        if let g = raw["grade"] as? String, !g.isEmpty { w.grade = g }
        if let u = raw["uptime_pct"] as? Double { w.uptimePct = u }
        else if let ui = raw["uptime_pct"] as? Int { w.uptimePct = Double(ui) }
        if let oc = raw["outage_count"] as? Int { w.outageCount = oc }
        if let td = raw["total_downtime_s"] as? Double { w.totalDowntimeS = td }
        else if let tdi = raw["total_downtime_s"] as? Int { w.totalDowntimeS = Double(tdi) }
        if let wo = raw["wan_outages"] as? Int { w.wanOutages = wo }
        if let ro = raw["router_outages"] as? Int { w.routerOutages = ro }
        if let wfo = raw["wifi_outages"] as? Int { w.wifiOutages = wfo }
        if let sp = raw["latency_spikes"] as? Int { w.latencySpikes = sp }
        if let rm = raw["roams"] as? Int { w.roams = rm }
        if let pk = raw["peak_issue_window"] as? String, !pk.isEmpty { w.peakIssueWindow = pk }
        if let spk = raw["sparkline"] as? String { w.sparkline = spk }
        if let ds = raw["daily_scores"] as? [Int] {
            w.dailyScores = ds.map { max(0, min(100, $0)) }
        } else if let dsAny = raw["daily_scores"] as? [Any] {
            w.dailyScores = dsAny.compactMap { ($0 as? NSNumber)?.intValue }.map { max(0, min(100, $0)) }
        }
        if let dbArr = raw["daily_buckets"] as? [[String: Any]] {
            w.dailyBuckets = dbArr.compactMap { b in
                guard let dt = b["date"] as? String, !dt.isEmpty else { return nil }
                let sc = (b["score"] as? NSNumber)?.intValue.clamped(to: 0...100)
                let out = (b["outages"] as? NSNumber)?.intValue ?? 0
                let down = (b["downtime_s"] as? NSNumber)?.doubleValue ?? 0.0
                let spk = (b["spikes"] as? NSNumber)?.intValue ?? 0
                let mon = (b["monitored"] as? Bool) ?? true
                return WeeklyDailyBucketItem(
                    date: dt,
                    score: sc,
                    outages: out,
                    downtimeS: down,
                    spikes: spk,
                    monitored: mon
                )
            }
        }
        if let nl = raw["new_lan_count"] as? Int { w.newLanCount = nl }
        if let nb = raw["new_ble_count"] as? Int { w.newBleCount = nb }
        if let ul = raw["unconfirmed_lan_count"] as? Int { w.unconfirmedLanCount = ul }
        if let aul = raw["active_unconfirmed_lan_count"] as? Int { w.activeUnconfirmedLanCount = aul }
        if let topArr = raw["top_unconfirmed"] as? [[String: Any]] {
            w.topUnconfirmed = topArr.compactMap { item in
                guard let ident = item["id"] as? String, !ident.isEmpty else { return nil }
                return WeeklyDeviceDwellItem(
                    id: ident,
                    kind: (item["kind"] as? String) ?? "lan",
                    alias: item["alias"] as? String,
                    vendor: item["vendor"] as? String,
                    trustState: (item["trust_state"] as? String) ?? "unconfirmed",
                    daysSeen: (item["days_seen"] as? Int) ?? 1,
                    dwellEwmaS: (item["dwell_ewma_s"] as? Double) ?? 0.0,
                    rawId: item["raw_id"] as? String,
                    label: item["label"] as? String,
                    lastIp: item["last_ip"] as? String,
                    activeNow: (item["active_now"] as? Bool) ?? false
                )
            }
        }
        return w
    }
}

private extension Int {
    func clamped(to range: ClosedRange<Int>) -> Int {
        Swift.min(range.upperBound, Swift.max(range.lowerBound, self))
    }
}

enum DeviceReviewFilter: String, Equatable, CaseIterable {
    case unconfirmed
    case online
    case suspicious
    case all
}

struct DeviceReviewItem: Equatable, Identifiable {
    var key: String
    var kind: String
    var rawId: String
    var displayName: String
    var alias: String? = nil
    var label: String? = nil
    var vendor: String? = nil
    var deviceClass: String? = nil
    var ip: String? = nil
    var activeNow: Bool = false
    var isNew: Bool = false
    var isRandomisedMac: Bool = false
    var isGateway: Bool = false
    var isSelf: Bool = false
    var trustState: String = "unconfirmed"
    var daysSeen: Int = 1
    var dwellEwmaS: Double = 0.0
    var todoHint: String? = nil

    var id: String { key }

    /// Clean display name guaranteed free of Unicode `…` so OCR truncation guards
    /// never mistake middle-shortened MAC hints for text clipping.
    var cleanTitle: String {
        let base = displayName.replacingOccurrences(of: "…", with: "..")
        return base.isEmpty ? rawId : base
    }

    static func parseResponse(_ data: Data) -> (
        items: [DeviceReviewItem],
        onlineLan: Int,
        unconfirmedLan: Int,
        activeUnconfirmedLan: Int,
        suspicious: Int
    )? {
        guard let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let arr = obj["devices"] as? [[String: Any]] else {
            return nil
        }
        let counts = (obj["counts"] as? [String: Any]) ?? [:]
        let items: [DeviceReviewItem] = arr.compactMap { d in
            guard let key = d["key"] as? String, !key.isEmpty else { return nil }
            let rawId = (d["raw_id"] as? String) ?? key
            let disp = (d["display_name"] as? String) ?? rawId
            return DeviceReviewItem(
                key: key,
                kind: (d["kind"] as? String) ?? "lan",
                rawId: rawId,
                displayName: disp,
                alias: d["alias"] as? String,
                label: d["label"] as? String,
                vendor: d["vendor"] as? String,
                deviceClass: d["device_class"] as? String,
                ip: d["ip"] as? String,
                activeNow: (d["active_now"] as? Bool) ?? false,
                isNew: (d["is_new"] as? Bool) ?? false,
                isRandomisedMac: (d["is_randomised_mac"] as? Bool) ?? false,
                isGateway: (d["is_gateway"] as? Bool) ?? false,
                isSelf: (d["is_self"] as? Bool) ?? false,
                trustState: (d["trust_state"] as? String) ?? "unconfirmed",
                daysSeen: (d["days_seen"] as? NSNumber)?.intValue ?? 1,
                dwellEwmaS: (d["dwell_ewma_s"] as? NSNumber)?.doubleValue ?? 0.0,
                todoHint: d["todo_hint"] as? String
            )
        }
        return (
            items: items,
            onlineLan: (counts["online_lan"] as? NSNumber)?.intValue ?? 0,
            unconfirmedLan: (counts["unconfirmed_lan"] as? NSNumber)?.intValue ?? 0,
            activeUnconfirmedLan: (counts["active_unconfirmed_lan"] as? NSNumber)?.intValue ?? 0,
            suspicious: (counts["suspicious"] as? NSNumber)?.intValue ?? 0
        )
    }
}

struct HistoryTimelineItem: Equatable, Identifiable {
    var id: String
    var ts: String
    var endedAt: String? = nil
    var category: String
    var eventType: String
    var severity: String
    var target: String? = nil
    var durationS: Double? = nil
    var ssid: String? = nil
    var bssid: String? = nil
    var gatewayIP: String? = nil
    var ip: String? = nil
    var mac: String? = nil
    var title: String
    var summary: String
    var todo: String? = nil

    var shortTimestamp: String {
        if let epoch = parseISO8601EpochSeconds(ts) {
            let dt = Date(timeIntervalSince1970: epoch)
            let fmt = DateFormatter()
            fmt.dateFormat = "MM-dd HH:mm:ss"
            return fmt.string(from: dt)
        }
        return String(ts.prefix(19))
    }

    static func parseResponse(_ data: Data) -> (items: [HistoryTimelineItem], counts: [String: Int])? {
        guard let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let arr = obj["entries"] as? [[String: Any]] else {
            return nil
        }
        var counts: [String: Int] = [:]
        if let rawCounts = obj["counts"] as? [String: Any] {
            for (k, v) in rawCounts {
                if let n = (v as? NSNumber)?.intValue {
                    counts[k] = n
                }
            }
        }
        let items: [HistoryTimelineItem] = arr.enumerated().compactMap { idx, e in
            let title = ((e["title"] as? String) ?? "").replacingOccurrences(of: "…", with: "..")
            guard !title.isEmpty else { return nil }
            let eid = (e["id"] as? String) ?? "hist:\(idx)"
            return HistoryTimelineItem(
                id: eid,
                ts: (e["ts"] as? String) ?? "",
                endedAt: e["ended_at"] as? String,
                category: (e["category"] as? String) ?? "network",
                eventType: (e["event_type"] as? String) ?? "event",
                severity: (e["severity"] as? String) ?? "info",
                target: e["target"] as? String,
                durationS: (e["duration_s"] as? NSNumber)?.doubleValue,
                ssid: e["ssid"] as? String,
                bssid: e["bssid"] as? String,
                gatewayIP: e["gateway_ip"] as? String,
                ip: e["ip"] as? String,
                mac: e["mac"] as? String,
                title: title,
                summary: ((e["summary"] as? String) ?? "").replacingOccurrences(of: "…", with: ".."),
                todo: (e["todo"] as? String)?.replacingOccurrences(of: "…", with: "..")
            )
        }
        return (items: items, counts: counts)
    }
}

struct CheckupUpnpRuleItem: Equatable, Identifiable {
    var id: String
    var proto: String
    var externalPort: Int
    var internalClient: String
    var internalPort: Int
    var descriptionText: String
    var hostLabel: String? = nil

    func formattedLine() -> String {
        var line = "\(proto) :\(externalPort) -> \(internalClient):\(internalPort)"
        if let host = hostLabel?.trimmingCharacters(in: .whitespacesAndNewlines), !host.isEmpty {
            line += " · \(host)"
        }
        let cleanDesc = descriptionText.trimmingCharacters(in: .whitespacesAndNewlines)
        if !cleanDesc.isEmpty {
            line += " (\(cleanDesc))"
        }
        return line.replacingOccurrences(of: "…", with: "..")
    }
}

struct CheckupFindingItem: Equatable, Identifiable {
    var id: String
    var plane: String      // "lan" | "wifi" | "ble" | "gateway"
    var title: String
    var subtitle: String?
    var confidence: String // "high" | "medium" | "low"
    var reasons: [String]
    var hostIP: String? = nil
    var hostMAC: String? = nil
}

/// Localize checkup fallback / BLE tracker titles when `zh == true`.
func localizeCheckupTitle(_ raw: String, zh: Bool) -> String {
    guard zh else { return raw }
    let s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    switch s.lowercased() {
    case "(hidden ssid)", "hidden ssid": return "<隐藏 SSID>"
    case "router / gateway": return "路由器 / 网关"
    case "lan host": return "局域网主机"
    case "ble tracker": return "蓝牙追踪器"
    case "unknown tracker": return "未知追踪器"
    case "apple airtag / find my", "apple airtag / find my accessory":
        return "Apple AirTag / 查找配件"
    case "apple find my tracker": return "Apple 查找追踪器"
    case "samsung smarttag": return "Samsung SmartTag 防丢器"
    case "tile tracker": return "Tile 防丢器"
    case "google find my tracker", "google find my device tracker":
        return "Google 查找设备追踪器"
    case "chipolo tracker": return "Chipolo 防丢器"
    case "pebblebee tracker": return "PebbleBee 防丢器"
    case "eufy smarttrack": return "Eufy 防丢器"
    default: return raw
    }
}

struct NotificationPrefsSnapshot: Equatable {
    var mode: String = "important" // "off" | "threats_only" | "important" | "all"
    var snoozed: Bool = false
    var snoozeUntil: String? = nil
    var desktopBanners: Bool = false
    var mobilePush: Bool = true
    var cooldownS: Int = 900

    static func parse(_ raw: [String: Any]?, nowEpoch: Double = Date().timeIntervalSince1970) -> NotificationPrefsSnapshot {
        guard let raw else { return NotificationPrefsSnapshot() }
        var p = NotificationPrefsSnapshot()
        if let m = (raw["mode"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
           ["off", "threats_only", "important", "all"].contains(m) {
            p.mode = m
        }
        if let db = raw["desktop_banners"] as? Bool { p.desktopBanners = db }
        if let mp = raw["mobile_push"] as? Bool { p.mobilePush = mp }
        if let cd = (raw["cooldown_s"] as? NSNumber)?.intValue { p.cooldownS = max(0, cd) }
        if let su = (raw["snooze_until"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
           !su.isEmpty {
            p.snoozeUntil = su
            if let exp = parseISO8601EpochSeconds(su) {
                p.snoozed = exp > nowEpoch
            }
        }
        if let explicitSnoozed = raw["snoozed"] as? Bool {
            p.snoozed = explicitSnoozed
        }
        return p
    }
}

struct CheckupGatewayDetailItem: Equatable, Identifiable {
    var id: String
    var code: String
    var severity: String
    var title: String
    var why: String
    var remediation: String
}

struct CheckupGatewaySnapshot: Equatable {
    var gatewayIP: String? = nil
    var verdict: String = "unavailable" // "clear" | "findings" | "unavailable"
    var upnpCount: Int = 0
    var upnpRules: [CheckupUpnpRuleItem] = []
    var natPmpEnabled: Bool = false
    var riskyPorts: [Int] = []
    var dnsHijacked: Bool = false
    var findings: [String] = []
    var findingsDetail: [CheckupGatewayDetailItem] = []
}

struct CheckupReportSnapshot: Equatable {
    var verdict: String = "clear" // "clear" | "findings" | "unavailable"
    var timestamp: String = ""
    var lanHostsScanned: Int = 0
    var wifiApsScanned: Int = 0
    var bleDevicesScanned: Int = 0
    var knownCamerasCount: Int = 0
    var portsProbed: Bool = false
    var wifiProbed: Bool = false
    var bleProbed: Bool = false
    var gatewayProbed: Bool = false
    var lanFindings: [CheckupFindingItem] = []
    var wifiFindings: [CheckupFindingItem] = []
    var bleFindings: [CheckupFindingItem] = []
    var gateway: CheckupGatewaySnapshot? = nil
    var errors: [String] = []

    var gatewayFindingCount: Int {
        guard let gw = gateway, gw.verdict == "findings" else { return 0 }
        return max(1, gw.findings.count)
    }

    var totalFindingsCount: Int {
        lanFindings.count + wifiFindings.count + bleFindings.count + gatewayFindingCount
    }

    var allFindings: [CheckupFindingItem] {
        var out = lanFindings + wifiFindings + bleFindings
        if let gw = gateway, gw.verdict == "findings" {
            let reasons = gw.findings.isEmpty ? ["Gateway security exposure detected"] : gw.findings
            out.append(
                CheckupFindingItem(
                    id: "gw:\(gw.gatewayIP ?? "router")",
                    plane: "gateway",
                    title: gw.gatewayIP ?? "Router / Gateway",
                    subtitle: nil,
                    confidence: (!gw.riskyPorts.isEmpty || gw.dnsHijacked) ? "high" : "medium",
                    reasons: reasons,
                    hostIP: gw.gatewayIP
                )
            )
        }
        return out
    }

    static func parse(_ data: Data, hostLabelsByIP: [String: String] = [:]) -> CheckupReportSnapshot? {
        guard let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let verdict = obj["verdict"] as? String, !verdict.isEmpty else {
            return nil
        }
        var snap = CheckupReportSnapshot()
        snap.verdict = verdict
        snap.timestamp = (obj["timestamp"] as? String) ?? ""
        snap.lanHostsScanned = (obj["lan_hosts_scanned"] as? Int) ?? 0
        snap.wifiApsScanned = (obj["wifi_aps_scanned"] as? Int) ?? 0
        snap.bleDevicesScanned = (obj["ble_devices_scanned"] as? Int) ?? 0
        snap.knownCamerasCount = (obj["known_cameras_count"] as? Int) ?? 0
        snap.portsProbed = (obj["ports_probed"] as? Bool) ?? false
        snap.wifiProbed = (obj["wifi_probed"] as? Bool) ?? false
        snap.bleProbed = (obj["ble_probed"] as? Bool) ?? false
        snap.gatewayProbed = (obj["gateway_probed"] as? Bool) ?? false
        snap.errors = (obj["errors"] as? [String]) ?? []

        if let lanArr = obj["lan_findings"] as? [[String: Any]] {
            var knownCount = 0
            var unknownFindings: [CheckupFindingItem] = []
            for (idx, item) in lanArr.enumerated() {
                if (item["known_device"] as? Bool) == true {
                    knownCount += 1
                    continue
                }
                let ip = (item["ip"] as? String) ?? ""
                let mac = (item["mac"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let label = (item["label"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let vendor = (item["vendor"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let knownLabel = hostLabelsByIP[ip]
                let title = (label?.isEmpty == false ? label! : (knownLabel?.isEmpty == false ? knownLabel! : (vendor?.isEmpty == false ? vendor! : ip)))
                let sub = (title == ip || ip.isEmpty) ? nil : ip
                unknownFindings.append(
                    CheckupFindingItem(
                        id: "lan:\(idx):\(ip)",
                        plane: "lan",
                        title: title.isEmpty ? "LAN Host" : title,
                        subtitle: sub,
                        confidence: (item["confidence"] as? String) ?? "medium",
                        reasons: (item["reasons"] as? [String]) ?? [],
                        hostIP: ip.isEmpty ? nil : ip,
                        hostMAC: (mac?.isEmpty == false) ? mac : nil
                    )
                )
            }
            snap.lanFindings = unknownFindings
            snap.knownCamerasCount = max(snap.knownCamerasCount, knownCount)
        }

        if let wifiArr = obj["wifi_findings"] as? [[String: Any]] {
            snap.wifiFindings = wifiArr.enumerated().map { idx, item in
                let ssid = (item["ssid"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let bssid = (item["bssid"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let rssi = item["rssi_dbm"] as? Int
                let title = (ssid?.isEmpty == false) ? ssid! : "(hidden SSID)"
                var subParts: [String] = []
                if let bssid, !bssid.isEmpty { subParts.append(bssid) }
                if let rssi { subParts.append("\(rssi) dBm") }
                return CheckupFindingItem(
                    id: "wifi:\(idx):\(bssid ?? title)",
                    plane: "wifi",
                    title: title,
                    subtitle: subParts.isEmpty ? nil : subParts.joined(separator: " · "),
                    confidence: (item["confidence"] as? String) ?? "medium",
                    reasons: (item["reasons"] as? [String]) ?? []
                )
            }
        }

        if let bleArr = obj["ble_findings"] as? [[String: Any]] {
            snap.bleFindings = bleArr.enumerated().map { idx, item in
                let ident = (item["identifier"] as? String) ?? ""
                let label = (item["label"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let vendor = (item["vendor"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let rssi = item["rssi_dbm"] as? Int
                let title = (label?.isEmpty == false ? label! : (vendor?.isEmpty == false ? vendor! : ident))
                let sub = rssi.map { "\($0) dBm" }
                return CheckupFindingItem(
                    id: "ble:\(idx):\(ident)",
                    plane: "ble",
                    title: title.isEmpty ? "BLE Tracker" : title,
                    subtitle: sub,
                    confidence: (item["confidence"] as? String) ?? "medium",
                    reasons: (item["reasons"] as? [String]) ?? []
                )
            }
        }

        if let gwObj = obj["gateway_audit"] as? [String: Any] {
            var gw = CheckupGatewaySnapshot()
            gw.gatewayIP = gwObj["gateway_ip"] as? String
            gw.verdict = (gwObj["verdict"] as? String) ?? "unavailable"
            if let maps = gwObj["upnp_mappings"] as? [[String: Any]] {
                gw.upnpCount = maps.count
                gw.upnpRules = maps.enumerated().compactMap { idx, m in
                    let ext = (m["external_port"] as? NSNumber)?.intValue ?? 0
                    guard ext > 0 else { return nil }
                    let proto = ((m["protocol"] as? String) ?? "TCP").uppercased()
                    let client = ((m["internal_client"] as? String) ?? "?").trimmingCharacters(in: .whitespacesAndNewlines)
                    let intPort = (m["internal_port"] as? NSNumber)?.intValue ?? ext
                    let desc = ((m["description"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    return CheckupUpnpRuleItem(
                        id: "upnp:\(idx):\(proto):\(ext)",
                        proto: proto,
                        externalPort: ext,
                        internalClient: client,
                        internalPort: intPort,
                        descriptionText: desc,
                        hostLabel: hostLabelsByIP[client]
                    )
                }
            }
            gw.natPmpEnabled = (gwObj["nat_pmp_enabled"] as? Bool) ?? false
            if let rp = gwObj["risky_ports"] as? [Int] {
                gw.riskyPorts = rp
            } else if let rpAny = gwObj["risky_ports"] as? [Any] {
                gw.riskyPorts = rpAny.compactMap { ($0 as? NSNumber)?.intValue }
            }
            gw.dnsHijacked = (gwObj["dns_nxdomain_hijacked"] as? Bool) ?? false
            gw.findings = (gwObj["findings"] as? [String]) ?? []
            if let detArr = gwObj["findings_detail"] as? [[String: Any]] {
                gw.findingsDetail = detArr.enumerated().compactMap { idx, d in
                    let title = ((d["title"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    let why = ((d["why"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    let rem = ((d["remediation"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !title.isEmpty || !why.isEmpty else { return nil }
                    let code = (d["code"] as? String) ?? "gw_\(idx)"
                    return CheckupGatewayDetailItem(
                        id: "\(code):\(idx)",
                        code: code,
                        severity: (d["severity"] as? String) ?? "medium",
                        title: title.replacingOccurrences(of: "…", with: ".."),
                        why: why.replacingOccurrences(of: "…", with: ".."),
                        remediation: rem.replacingOccurrences(of: "…", with: "..")
                    )
                }
            }
            snap.gateway = gw
        }

        return snap
    }

    func formattedMarkdown(zh: Bool) -> String {
        var lines: [String] = []
        if zh {
            let verdictText: String = {
                switch verdict {
                case "clear": return "未发现异常"
                case "findings": return "发现 \(totalFindingsCount) 项风险提示"
                default: return "传感器暂不可用"
                }
            }()
            lines.append("# diting 房间隐私与路由器安全体检")
            lines.append("")
            lines.append("- **结论**：\(verdictText)")
            if !timestamp.isEmpty { lines.append("- **时间**：\(timestamp)") }
            lines.append("- **局域网摄像排查**：发现 \(lanFindings.count) 项（扫描 \(lanHostsScanned) 台主机）")
            lines.append("- **可疑直连热点**：发现 \(wifiFindings.count) 项（扫描 \(wifiApsScanned) 个热点）")
            lines.append("- **蓝牙防丢器排查**：发现 \(bleFindings.count) 项（扫描 \(bleDevicesScanned) 个设备）")
            if let gw = gateway {
                let gwLine = (gw.verdict == "clear")
                    ? "未见高危端口、UPnP 映射或 DNS 劫持"
                    : (gw.verdict == "findings" ? "发现 \(max(1, gw.findings.count)) 项暴露风险" : "未获取")
                lines.append("- **路由器与 DNS 安全**：\(gwLine)")
            }
        } else {
            let verdictText: String = {
                switch verdict {
                case "clear": return "All Clear"
                case "findings": return "\(totalFindingsCount) Finding(s)"
                default: return "Sensors Unavailable"
                }
            }()
            lines.append("# diting Room Privacy & Router Checkup")
            lines.append("")
            lines.append("- **Verdict**: \(verdictText)")
            if !timestamp.isEmpty { lines.append("- **Timestamp**: \(timestamp)") }
            lines.append("- **LAN Surveillance**: \(lanFindings.count) finding(s) (\(lanHostsScanned) hosts scanned)")
            lines.append("- **Wi-Fi Spy-APs**: \(wifiFindings.count) finding(s) (\(wifiApsScanned) APs scanned)")
            lines.append("- **BLE Trackers**: \(bleFindings.count) finding(s) (\(bleDevicesScanned) devices scanned)")
            if let gw = gateway {
                let gwLine = (gw.verdict == "clear")
                    ? "Clear (no risky ports, UPnP forwards, or DNS hijack)"
                    : (gw.verdict == "findings" ? "\(max(1, gw.findings.count)) exposure(s)" : "Unavailable")
                lines.append("- **Router & DNS Audit**: \(gwLine)")
            }
        }
        let items = allFindings
        if !items.isEmpty {
            lines.append("")
            lines.append(zh ? "## 风险详情" : "## Findings")
            for item in items {
                let sub = item.subtitle.map { " (\($0))" } ?? ""
                let localizedReasons = item.reasons.map { localizeCheckupReason($0, zh: zh) }
                let reason = localizedReasons.joined(separator: zh ? "；" : "; ")
                let confLabel: String = {
                    let lc = item.confidence.lowercased()
                    guard zh else { return lc.uppercased() }
                    switch lc {
                    case "high": return "高危"
                    case "low": return "提示"
                    default: return "中危"
                    }
                }()
                let dispTitle = localizeCheckupTitle(item.title, zh: zh)
                lines.append("- **[\(confLabel)] \(dispTitle)\(sub)**\(reason.isEmpty ? "" : " — \(reason)")")
            }
        }
        if let gw = gateway, !gw.upnpRules.isEmpty {
            lines.append("")
            lines.append(zh ? "## UPnP 端口映射规则" : "## UPnP Port-Forwarding Rules")
            for rule in gw.upnpRules {
                lines.append("- `\(rule.formattedLine())`")
            }
        }
        lines.append("")
        lines.append(zh
            ? "> 物理边界说明：离线 SD 卡或 4G/5G 摄像头不产生本地网络信号，请结合肉眼与光学排查。"
            : "> Physical boundary: offline SD-card or cellular cameras emit no local RF traffic; pair with visual inspection.")
        return lines.joined(separator: "\n")
    }
}

struct MenuSnapshot: Equatable {
    var daemonRunning: Bool = false
    var daemonPid: Int? = nil
    var plistInstalled: Bool = false
    var version: String = ""
    var linkState: String? = nil
    var ssid: String? = nil
    var rssiDbm: Int? = nil
    var gatewayRttMs: Double? = nil
    var wanRttMs: Double? = nil
    var wanLossPct: Double? = nil
    var lanCount: Int = 0
    var bleCount: Int = 0
    var recentOutages: Int = 0
    var scene: String? = nil
    var companionPaired: Bool = false
    var companionAwaitingScan: Bool = false
    var companionPeers: [CompanionPeerItem] = []
    var cameraEnabled: Bool = false
    var companionChannel: String? = nil
    var companionRelayURL: String? = nil
    var companionQRURI: String? = nil
    var weekly: WeeklySummarySnapshot? = nil
    var notificationPrefs: NotificationPrefsSnapshot = NotificationPrefsSnapshot()

    var isAssociated: Bool {
        ssid != nil || linkState == "associated" || rssiDbm != nil
    }

    var isSSIDRedacted: Bool {
        isAssociated && (ssid == nil || ssid?.isEmpty == true)
    }
}

/// Encode `diting-pair://v<ver>/<channel>?k=<key_b64>&relay=<relay_url>[&fp=<fp>]`
/// identically to `diting.companion.protocol.pairing.encode_pairing`.
func buildDitingPairingURI(
    version: Int,
    channel: String,
    keyB64: String,
    relayURL: String,
    fingerprint: String? = nil
) -> String? {
    guard version > 0, !channel.isEmpty, !channel.contains("/"),
          !keyB64.isEmpty, !relayURL.isEmpty else {
        return nil
    }
    var queryAllowed = CharacterSet.alphanumerics
    queryAllowed.insert(charactersIn: "-._~")
    guard let encChan = channel.addingPercentEncoding(withAllowedCharacters: queryAllowed),
          let encKey = keyB64.addingPercentEncoding(withAllowedCharacters: queryAllowed),
          let encRelay = relayURL.addingPercentEncoding(withAllowedCharacters: queryAllowed) else {
        return nil
    }
    var uri = "diting-pair://v\(version)/\(encChan)?k=\(encKey)&relay=\(encRelay)"
    if let fp = fingerprint, !fp.isEmpty,
       let encFp = fp.addingPercentEncoding(withAllowedCharacters: queryAllowed) {
        uri += "&fp=\(encFp)"
    }
    return uri
}

/// Render a crisp nearest-neighbor QR `NSImage` via CoreImage `CIQRCodeGenerator`.
func makePairingQRImage(_ payload: String, size: CGFloat = 140) -> NSImage? {
    guard !payload.isEmpty else { return nil }
    let filter = CIFilter.qrCodeGenerator()
    filter.message = Data(payload.utf8)
    filter.correctionLevel = "M"
    guard let ciImage = filter.outputImage else { return nil }
    let extent = ciImage.extent.integral
    guard extent.width > 0, extent.height > 0 else { return nil }
    let scale = size / extent.width
    let transformed = ciImage.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    let useSoftware = MTLCreateSystemDefaultDevice() == nil
    let context = CIContext(options: [.useSoftwareRenderer: useSoftware])
    guard let cgImage = context.createCGImage(transformed, from: transformed.extent) else {
        return nil
    }
    return NSImage(cgImage: cgImage, size: NSSize(width: size, height: size))
}

// MARK: - Observable ViewModel

enum RelayReachabilityState: Equatable {
    case idle
    case checking
    case reachable
    case unreachable
}

final class MenuBarViewModel: ObservableObject {
    @Published var snapshot: MenuSnapshot = MenuSnapshot()
    @Published var zh: Bool = (detectHelperLang() == .zh)
    @Published var cliAvailable: Bool = false

    @Published var daemonBusy: Bool = false
    @Published var notificationsExpanded: Bool = false
    @Published var notifyBusy: Bool = false
    @Published var pairingExpanded: Bool = false
    @Published var pairingBusy: Bool = false
    @Published var cameraBusy: Bool = false
    @Published var activeQRURI: String? = nil
    @Published var activeChannel: String? = nil
    @Published var activeRelayURL: String? = nil
    @Published var qrImage: NSImage? = nil
    @Published var relayReachability: RelayReachabilityState = .idle
    @Published var inlineNotice: String? = nil
    @Published var inlineIsError: Bool = false

    @Published var checkupExpanded: Bool = false
    @Published var checkupRunning: Bool = false
    @Published var checkupCancelled: Bool = false
    @Published var checkupReport: CheckupReportSnapshot? = nil
    @Published var checkupError: String? = nil

    @Published var devicesExpanded: Bool = false
    @Published var devicesLoading: Bool = false
    @Published var devicesMutatingKey: String? = nil
    @Published var devicesFilter: DeviceReviewFilter = .unconfirmed
    @Published var devicesItems: [DeviceReviewItem] = []
    @Published var devicesError: String? = nil
    @Published var confirmTrustActive: Bool = false
    @Published var copiedDeviceKey: String? = nil

    @Published var historyExpanded: Bool = false
    @Published var historyLoading: Bool = false
    @Published var historyCategory: String = "all"
    @Published var historySince: String = "24h"
    @Published var historySearch: String = ""
    @Published var historyItems: [HistoryTimelineItem] = []
    @Published var historyCounts: [String: Int] = [:]
    @Published var historyExpandedItemID: String? = nil
    @Published var historyError: String? = nil
    @Published var copiedHistory: Bool = false
    @Published var copiedHistoryItemID: String? = nil

    @Published var copiedLink: Bool = false
    @Published var copiedReport: Bool = false
    @Published var copiedCheckup: Bool = false
    @Published var copiedUpnpRules: Bool = false
    @Published var confirmRotate: Bool = false
    @Published var confirmUnpair: Bool = false

    var onToggleDaemon: (() -> Void)?
    var onRestartDaemon: (() -> Void)?
    var onToggleLoginItem: (() -> Void)?
    var onSetNotificationMode: ((_ mode: String) -> Void)?
    var onSnoozeNotifications: ((_ duration: String) -> Void)?
    var onResumeNotifications: (() -> Void)?
    var onToggleDesktopBanners: (() -> Void)?
    var onToggleMobilePush: (() -> Void)?
    var onMintOrRotatePairing: (() -> Void)?
    var onUnpair: (() -> Void)?
    var onToggleCamera: (() -> Void)?
    var onCopyWeeklyReport: (() -> Void)?
    var onOpenTUI: (() -> Void)?
    var onRunCheckup: (() -> Void)?
    var onCancelCheckup: ((Bool) -> Void)?
    var onCopyCheckupReport: (() -> Void)?
    var onLoadDevices: (() -> Void)?
    var onSetDeviceTrust: ((_ target: String, _ action: String) -> Void)?
    var onTrustActiveDevices: (() -> Void)?
    var onLoadHistory: ((_ since: String, _ category: String) -> Void)?
    var onCopyHistoryMarkdown: ((_ since: String, _ category: String, _ search: String) -> Void)?
    var onOpenRouterAdmin: ((_ gatewayIP: String) -> Void)?
    var onOpenPermissions: (() -> Void)?
    var onQuit: (() -> Void)?

    private var probeTask: URLSessionDataTask?
    private var probeGen: Int = 0

    func applySnapshot(_ snap: MenuSnapshot, cliAvailable: Bool, forceZh: Bool? = nil) {
        self.zh = forceZh ?? (detectHelperLang() == .zh)
        self.cliAvailable = cliAvailable
        self.snapshot = snap

        if snap.companionPaired {
            if activeQRURI == nil || activeChannel != snap.companionChannel {
                activeQRURI = snap.companionQRURI
                activeChannel = snap.companionChannel
                activeRelayURL = snap.companionRelayURL
                if let uri = snap.companionQRURI {
                    qrImage = makePairingQRImage(uri, size: 136)
                }
            }
        } else {
            activeQRURI = nil
            activeChannel = nil
            activeRelayURL = nil
            qrImage = nil
            relayReachability = .idle
        }
    }

    private func collapseOtherDrawers(except target: String) {
        if target != "notifications" {
            notificationsExpanded = false
        }
        if target != "pairing" {
            pairingExpanded = false
            probeTask?.cancel()
        }
        if target != "checkup" && !checkupRunning {
            checkupExpanded = false
        }
        if target != "devices" {
            devicesExpanded = false
            confirmTrustActive = false
        }
        if target != "history" {
            historyExpanded = false
        }
    }

    func toggleNotificationsDrawer() {
        inlineNotice = nil
        if notificationsExpanded {
            notificationsExpanded = false
            return
        }
        collapseOtherDrawers(except: "notifications")
        notificationsExpanded = true
    }

    func togglePairingDrawer() {
        confirmRotate = false
        confirmUnpair = false
        inlineNotice = nil
        if pairingExpanded {
            pairingExpanded = false
            probeTask?.cancel()
            return
        }
        collapseOtherDrawers(except: "pairing")
        pairingExpanded = true
        if snapshot.companionPaired {
            if let uri = activeQRURI ?? snapshot.companionQRURI {
                activeQRURI = uri
                qrImage = makePairingQRImage(uri, size: 136)
            }
            if let relay = activeRelayURL ?? snapshot.companionRelayURL {
                probeRelayHealth(relay)
            }
        } else {
            // Unpaired: mint a fresh channel immediately so the QR appears in one click.
            onMintOrRotatePairing?()
        }
    }

    func toggleCheckupDrawer() {
        if checkupExpanded && !checkupRunning {
            checkupExpanded = false
            return
        }
        collapseOtherDrawers(except: "checkup")
        checkupExpanded = true
        if !checkupRunning && checkupReport == nil {
            checkupCancelled = false
            onRunCheckup?()
        }
    }

    func toggleDevicesDrawer(filter: DeviceReviewFilter = .unconfirmed) {
        confirmTrustActive = false
        if devicesExpanded && devicesFilter == filter {
            devicesExpanded = false
            return
        }
        collapseOtherDrawers(except: "devices")
        devicesFilter = filter
        devicesExpanded = true
        onLoadDevices?()
    }

    func toggleHistoryDrawer(preferredCategory: String? = nil, preferredSince: String? = nil) {
        if let cat = preferredCategory {
            if historyExpanded && historyCategory == cat && (preferredSince == nil || historySince == preferredSince) {
                historyExpanded = false
                return
            }
            historyCategory = cat
            if let s = preferredSince {
                historySince = s
            }
        } else if historyExpanded {
            historyExpanded = false
            return
        }
        collapseOtherDrawers(except: "history")
        historyExpanded = true
        onLoadHistory?(historySince, historyCategory)
    }

    func selectHistoryFilter(category: String? = nil, since: String? = nil) {
        if let category { historyCategory = category }
        if let since { historySince = since }
        historyExpandedItemID = nil
        onLoadHistory?(historySince, historyCategory)
    }

    /// Idempotently open (never toggle-close) the drawer matching a clicked macOS notification.
    func openDrawerForNotification(drawer: String, category: String? = nil) {
        inlineNotice = nil
        let cleanDrawer = drawer.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch cleanDrawer {
        case "devices":
            collapseOtherDrawers(except: "devices")
            checkupExpanded = false
            confirmTrustActive = false
            devicesFilter = .unconfirmed
            devicesExpanded = true
            onLoadDevices?()
        case "checkup":
            collapseOtherDrawers(except: "checkup")
            checkupExpanded = true
            if !checkupRunning && checkupReport == nil {
                checkupCancelled = false
                onRunCheckup?()
            }
        default:
            let validCategories: Set<String> = ["all", "outages", "network", "devices", "security"]
            let rawCat = category?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
            let resolvedCat = validCategories.contains(rawCat) ? rawCat : "all"
            collapseOtherDrawers(except: "history")
            checkupExpanded = false
            historyCategory = resolvedCat
            historyExpandedItemID = nil
            historyExpanded = true
            onLoadHistory?(historySince, historyCategory)
        }
    }

    var filteredDeviceItems: [DeviceReviewItem] {
        switch devicesFilter {
        case .unconfirmed:
            return devicesItems.filter { $0.trustState != "confirmed" && !$0.isGateway && !$0.isSelf }
        case .online:
            return devicesItems.filter { $0.activeNow }
        case .suspicious:
            return devicesItems.filter { $0.trustState == "suspicious" }
        case .all:
            return devicesItems
        }
    }

    var filteredHistoryItems: [HistoryTimelineItem] {
        let q = historySearch.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return historyItems }
        return historyItems.filter { item in
            item.title.lowercased().contains(q)
                || item.summary.lowercased().contains(q)
                || (item.ssid?.lowercased().contains(q) == true)
                || (item.ip?.lowercased().contains(q) == true)
                || (item.mac?.lowercased().contains(q) == true)
                || (item.gatewayIP?.lowercased().contains(q) == true)
                || item.category.lowercased().contains(q)
        }
    }

    func cancelCheckup(hideDrawer: Bool = false) {
        if let onCancelCheckup {
            onCancelCheckup(hideDrawer)
        } else {
            checkupRunning = false
            checkupError = nil
            if hideDrawer {
                checkupExpanded = false
                checkupCancelled = false
            } else {
                checkupCancelled = (checkupReport == nil)
            }
        }
    }

    func handleMintedPairing(qrURI: String, channel: String, relayURL: String) {
        activeQRURI = qrURI
        activeChannel = channel
        activeRelayURL = relayURL
        qrImage = makePairingQRImage(qrURI, size: 136)
        confirmRotate = false
        confirmUnpair = false
        inlineNotice = nil
        inlineIsError = false
        pairingExpanded = true
        probeRelayHealth(relayURL)
    }

    func probeRelayHealth(_ relayURL: String) {
        let trimmed = relayURL.trimmingCharacters(in: CharacterSet(charactersIn: "/ "))
        guard !trimmed.isEmpty, let url = URL(string: trimmed + "/") else {
            relayReachability = .unreachable
            return
        }
        probeTask?.cancel()
        probeGen += 1
        let gen = probeGen
        relayReachability = .checking
        var req = URLRequest(url: url)
        req.timeoutInterval = 5.0
        let task = URLSession.shared.dataTask(with: req) { [weak self] _, resp, err in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            let ok = (err == nil) && (200..<300).contains(code)
            DispatchQueue.main.async {
                guard let self, self.probeGen == gen else { return }
                self.relayReachability = ok ? .reachable : .unreachable
            }
        }
        probeTask = task
        task.resume()
    }

    func copyPairingURI() {
        guard let uri = activeQRURI, !uri.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(uri, forType: .string)
        copiedLink = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
            self?.copiedLink = false
        }
    }
}

// MARK: - Canonical Pixel-Art Beast Mark (`assets/logo-mark.svg`)

private struct DitingBeastMarkShape: Shape {
    func path(in rect: CGRect) -> Path {
        let sx = rect.width / 72.0
        let sy = rect.height / 52.0
        func r(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> CGRect {
            CGRect(
                x: rect.minX + x * sx,
                y: rect.minY + y * sy,
                width: w * sx,
                height: h * sy
            )
        }
        var body = Path()
        body.addRect(r(16, 0, 8, 16))
        body.addRect(r(0, 16, 64, 8))
        // Row y=24..32 excluding the eye cutout at x=8..16
        body.addRect(r(0, 24, 8, 8))
        body.addRect(r(16, 24, 56, 8))
        body.addRect(r(0, 32, 72, 8))
        body.addRect(r(8, 40, 16, 8))
        body.addRect(r(48, 40, 16, 8))
        body.addRect(r(0, 50, 72, 2))
        return body
    }
}

struct DitingBeastMarkView: View {
    var width: CGFloat = 21
    var color: Color = DitingPopoverTheme.brandOrange

    var body: some View {
        let height = width * (52.0 / 72.0)
        DitingBeastMarkShape()
            .fill(color)
            .frame(width: width, height: height)
    }
}

// MARK: - Reusable Hover Controls

private struct PopoverIconButton: View {
    let symbol: String
    let help: String
    var active: Bool = false
    var disabled: Bool = false
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(
                    active
                        ? DitingPopoverTheme.brandOrange
                        : (hovered ? DitingPopoverTheme.fgPrimary : DitingPopoverTheme.fgSecondary)
                )
                .frame(width: 28, height: 26)
                .background(
                    RoundedRectangle(cornerRadius: 5)
                        .fill(
                            active
                                ? DitingPopoverTheme.brandOrange.opacity(0.16)
                                : (hovered ? DitingPopoverTheme.bgHover : Color.clear)
                        )
                )
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .opacity(disabled ? 0.4 : 1.0)
        .help(help)
        .onHover { hovered = $0 }
    }
}

private struct PopoverPillButton: View {
    let title: String
    var symbol: String? = nil
    var tint: Color = DitingPopoverTheme.fgSecondary
    var prominent: Bool = false
    var active: Bool = false
    var disabled: Bool = false
    var helpText: String? = nil
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 4) {
                if let symbol {
                    Image(systemName: symbol)
                        .font(.system(size: 11, weight: .semibold))
                }
                Text(title)
                    .font(.system(size: 11.5, weight: .medium))
                    .lineLimit(1)
            }
            .fixedSize(horizontal: true, vertical: false)
            .foregroundStyle(
                prominent
                    ? Color.black
                    : (active
                        ? DitingPopoverTheme.brandOrange
                        : (hovered ? DitingPopoverTheme.fgPrimary : tint))
            )
            .padding(.horizontal, 9)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 5)
                    .fill(
                        prominent
                            ? (hovered ? DitingPopoverTheme.brandOrange.opacity(0.9) : DitingPopoverTheme.brandOrange)
                            : (active
                                ? DitingPopoverTheme.brandOrange.opacity(0.16)
                                : (hovered ? DitingPopoverTheme.bgHover : DitingPopoverTheme.bgElevated))
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 5)
                    .strokeBorder(
                        prominent
                            ? Color.clear
                            : (active ? DitingPopoverTheme.brandOrange.opacity(0.45) : Color.white.opacity(0.08)),
                        lineWidth: 1
                    )
            )
        }
        .buttonStyle(.plain)
        .fixedSize(horizontal: true, vertical: false)
        .disabled(disabled)
        .opacity(disabled ? 0.45 : 1.0)
        .help(helpText ?? title)
        .onHover { hovered = $0 }
    }
}

// MARK: - Main Popover View

struct MenuBarPopoverView: View {
    @ObservedObject var vm: MenuBarViewModel

    private func tr(_ en: String, _ zh: String) -> String {
        vm.zh ? zh : en
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            headerBar
            if vm.notificationsExpanded {
                dividerLine
                notificationsSection
            }
            dividerLine
            liveLinkSection
            if vm.devicesExpanded {
                dividerLine
                devicesSection
            }
            dividerLine
            weeklyHealthSection
            if vm.historyExpanded {
                dividerLine
                historySection
            }
            dividerLine
            companionSection
            if vm.checkupExpanded {
                dividerLine
                checkupSection
            }
            dividerLine
            footerBar
        }
        .frame(width: DitingPopoverTheme.popoverWidth)
        .background(DitingPopoverTheme.bgCanvas)
        .environment(\.colorScheme, .dark)
    }

    private var dividerLine: some View {
        Rectangle()
            .fill(DitingPopoverTheme.divider)
            .frame(height: 1)
    }

    // MARK: Zone 1 — Calm Monochrome Header Bar (symmetrical 12pt vertical padding)

    private var headerBar: some View {
        let np = vm.snapshot.notificationPrefs
        let alertsMuted = (np.mode == "off") || np.snoozed
        return HStack(spacing: 8) {
            DitingBeastMarkView(
                width: 21,
                color: vm.snapshot.daemonRunning
                    ? DitingPopoverTheme.brandOrange
                    : DitingPopoverTheme.fgTertiary
            )
            Text("diting")
                .font(.system(size: 14, weight: .bold, design: .monospaced))
                .foregroundStyle(DitingPopoverTheme.fgPrimary)

            headerStatusLabel

            Spacer(minLength: 4)

            PopoverIconButton(
                symbol: alertsMuted ? "bell.slash" : "bell",
                help: tr("Notifications & startup settings", "通知与自启设置"),
                active: vm.notificationsExpanded || alertsMuted,
                disabled: !vm.cliAvailable
            ) {
                vm.toggleNotificationsDrawer()
            }

            PopoverIconButton(
                symbol: "qrcode",
                help: tr("Mobile pairing QR", "手机扫码配对"),
                active: vm.pairingExpanded,
                disabled: !vm.cliAvailable
            ) {
                vm.togglePairingDrawer()
            }

            if vm.snapshot.daemonRunning {
                PopoverIconButton(
                    symbol: "arrow.clockwise",
                    help: tr("Restart daemon", "重启后台守护进程"),
                    disabled: !vm.cliAvailable || vm.daemonBusy
                ) {
                    vm.onRestartDaemon?()
                }
            }

            PopoverIconButton(
                symbol: vm.snapshot.daemonRunning ? "stop.circle" : "play.circle.fill",
                help: vm.snapshot.daemonRunning
                    ? tr("Stop daemon", "停止后台守护进程")
                    : tr("Start daemon", "启动后台守护进程"),
                active: !vm.snapshot.daemonRunning,
                disabled: !vm.cliAvailable || vm.daemonBusy
            ) {
                vm.onToggleDaemon?()
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var headerStatusLabel: some View {
        let running = vm.snapshot.daemonRunning
        let dotColor: Color = {
            switch dotStateForSnapshot(vm.snapshot) {
            case .off: return DitingPopoverTheme.fgTertiary
            case .healthy: return DitingPopoverTheme.okGreen
            case .warning: return DitingPopoverTheme.brandOrange
            case .alert: return DitingPopoverTheme.alertRed
            }
        }()
        let label: String = {
            guard running else { return tr("Stopped", "未运行") }
            if let sc = vm.snapshot.scene, !sc.isEmpty {
                return localizedScene(sc)
            }
            return tr("Active", "监听中")
        }()

        return HStack(spacing: 5) {
            Circle()
                .fill(dotColor)
                .frame(width: 6, height: 6)
            Text(label)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(running ? DitingPopoverTheme.fgSecondary : DitingPopoverTheme.fgTertiary)
                .lineLimit(1)
        }
        .padding(.leading, 2)
    }

    // MARK: Zone 1B — Inline Notifications & Startup Settings Drawer

    private var notificationsSection: some View {
        let np = vm.snapshot.notificationPrefs
        return VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 6) {
                Text(tr("Notifications & Startup", "通知与启动设置"))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .lineLimit(1)

                Spacer(minLength: 4)

                PopoverIconButton(
                    symbol: "xmark",
                    help: tr("Close settings", "收起设置")
                ) {
                    vm.notificationsExpanded = false
                }
            }

            VStack(alignment: .leading, spacing: 5) {
                Text(tr("Alert level", "提醒范围"))
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)

                HStack(spacing: 5) {
                    notifyModeChip("important", label: tr("Important", "仅重要"), current: np.mode)
                    notifyModeChip("threats_only", label: tr("Security", "仅安全"), current: np.mode)
                    notifyModeChip("all", label: tr("All", "全部"), current: np.mode)
                    notifyModeChip("off", label: tr("Off", "关闭"), current: np.mode)
                    Spacer(minLength: 0)
                }

                Text(notifyModeSummaryText(np.mode))
                    .font(.system(size: 10.5))
                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack(spacing: 6) {
                if np.snoozed {
                    Text(tr("Paused temporarily", "当前已暂停提醒"))
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundStyle(DitingPopoverTheme.brandOrange)
                    PopoverPillButton(
                        title: tr("Resume", "恢复提醒"),
                        tint: DitingPopoverTheme.brandOrange,
                        disabled: vm.notifyBusy
                    ) {
                        vm.onResumeNotifications?()
                    }
                } else {
                    Text(tr("Temporary pause", "临时免打扰"))
                        .font(.system(size: 10.5))
                        .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    PopoverPillButton(
                        title: tr("1h", "暂停 1h"),
                        disabled: vm.notifyBusy || np.mode == "off"
                    ) {
                        vm.onSnoozeNotifications?("1h")
                    }
                    PopoverPillButton(
                        title: tr("8h", "暂停 8h"),
                        disabled: vm.notifyBusy || np.mode == "off"
                    ) {
                        vm.onSnoozeNotifications?("8h")
                    }
                }
                Spacer(minLength: 0)
            }

            VStack(alignment: .leading, spacing: 6) {
                calmSettingToggleRow(
                    title: tr("Mac banners", "Mac 桌面弹窗"),
                    valueText: np.desktopBanners ? tr("On", "开启") : tr("Off", "关闭"),
                    isOn: np.desktopBanners,
                    disabled: vm.notifyBusy || np.mode == "off"
                ) {
                    vm.onToggleDesktopBanners?()
                }
                calmSettingToggleRow(
                    title: tr("Phone push", "手机远程推送"),
                    valueText: np.mobilePush ? tr("On", "开启") : tr("Off", "关闭"),
                    isOn: np.mobilePush,
                    disabled: vm.notifyBusy || np.mode == "off"
                ) {
                    vm.onToggleMobilePush?()
                }
                calmSettingToggleRow(
                    title: tr("Launch at login", "登录 Mac 时自动启动"),
                    valueText: vm.snapshot.plistInstalled ? tr("On", "开启") : tr("Off", "关闭"),
                    isOn: vm.snapshot.plistInstalled,
                    disabled: !vm.cliAvailable || vm.daemonBusy
                ) {
                    vm.onToggleLoginItem?()
                }
            }
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgPanel))
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func notifyModeChip(_ mode: String, label: String, current: String) -> some View {
        let selected = current == mode
        return Button {
            vm.onSetNotificationMode?(mode)
        } label: {
            Text(label)
                .font(.system(size: 11, weight: selected ? .semibold : .medium))
                .foregroundStyle(selected ? DitingPopoverTheme.fgPrimary : DitingPopoverTheme.fgSecondary)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(selected ? DitingPopoverTheme.bgHover : DitingPopoverTheme.bgPanel)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 4)
                        .strokeBorder(
                            selected ? Color.white.opacity(0.28) : Color.white.opacity(0.07),
                            lineWidth: 1
                        )
                )
        }
        .buttonStyle(.plain)
        .disabled(vm.notifyBusy)
    }

    private func notifyModeSummaryText(_ mode: String) -> String {
        switch mode {
        case "off":
            return tr(
                "All Mac banners and phone pushes are silenced.",
                "已关闭所有 Mac 弹窗与手机推送，仅在面板内静默记录。"
            )
        case "threats_only":
            return tr(
                "Only notify on Wi-Fi spoofing, ARP tampering, or tracking risks.",
                "仅在检测到钓鱼热点、网关篡改或疑似追踪器时提醒。"
            )
        case "all":
            return tr(
                "Notify on security risks, internet drops, new home devices, and link jitter.",
                "对安全风险、断网、家庭新设备与明显网络抖动均发送提醒。"
            )
        default:
            return tr(
                "Only notify on security risks, real internet drops, and new devices at home.",
                "仅在安全风险、真实断网或家庭网络出现陌生设备时提醒。"
            )
        }
    }

    private func calmSettingToggleRow(
        title: String,
        valueText: String,
        isOn: Bool,
        disabled: Bool,
        action: @escaping () -> Void
    ) -> some View {
        HStack(spacing: 8) {
            Text(title)
                .font(.system(size: 11))
                .foregroundStyle(DitingPopoverTheme.fgSecondary)
                .lineLimit(1)
            Spacer(minLength: 6)
            Button(action: action) {
                Text(valueText)
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(isOn ? DitingPopoverTheme.fgPrimary : DitingPopoverTheme.fgTertiary)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 2.5)
                    .background(
                        RoundedRectangle(cornerRadius: 4)
                            .fill(isOn ? DitingPopoverTheme.bgHover : DitingPopoverTheme.bgElevated)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 4)
                            .strokeBorder(
                                isOn ? Color.white.opacity(0.22) : Color.white.opacity(0.07),
                                lineWidth: 1
                            )
                    )
            }
            .buttonStyle(.plain)
            .disabled(disabled)
            .opacity(disabled ? 0.45 : 1.0)
        }
    }

    // MARK: Zone 2 — Calm Live Wi-Fi Verdict, Metrics Strip & Home Review Callout

    private var quietLoginToggleLink: some View {
        Button {
            vm.onToggleLoginItem?()
        } label: {
            Text(
                vm.snapshot.plistInstalled
                    ? tr("Launch at login: On", "开机自启：开")
                    : tr("Launch at login: Off", "开机自启：关")
            )
            .font(.system(size: 11))
            .foregroundStyle(DitingPopoverTheme.fgTertiary)
            .lineLimit(1)
        }
        .buttonStyle(.plain)
        .disabled(!vm.cliAvailable || vm.daemonBusy)
    }

    @ViewBuilder
    private var wifiAssociationTitleView: some View {
        if let ssid = vm.snapshot.ssid, !ssid.isEmpty {
            Text(ssid)
                .font(.system(size: 13.5, weight: .semibold))
                .foregroundStyle(DitingPopoverTheme.fgPrimary)
                .lineLimit(1)
                .truncationMode(.tail)
        } else if vm.snapshot.isAssociated {
            Button {
                vm.onOpenPermissions?()
            } label: {
                HStack(spacing: 4) {
                    Text(tr("(SSID protected · grant Location)", "（名称受定位保护 · 点击授权）"))
                        .font(.system(size: 11.5, weight: .medium))
                        .lineLimit(1)
                    Image(systemName: "arrow.up.right")
                        .font(.system(size: 10, weight: .semibold))
                }
                .foregroundStyle(DitingPopoverTheme.brandOrange)
            }
            .buttonStyle(.plain)
        } else {
            Text(tr("(not associated)", "（未连接 Wi-Fi）"))
                .font(.system(size: 12.5))
                .italic()
                .foregroundStyle(DitingPopoverTheme.alertRed)
                .lineLimit(1)
        }
    }

    private var liveVerdictAndTint: (text: String, color: Color) {
        if !vm.snapshot.isAssociated {
            return (
                tr(
                    "Wi-Fi is disconnected — connect to a network to monitor link quality.",
                    "当前未连接 Wi-Fi，连接网络后将自动持续监测。"
                ),
                DitingPopoverTheme.alertRed
            )
        }
        if let loss = vm.snapshot.wanLossPct, loss >= 20.0 {
            return (
                tr(
                    "Internet connection is dropping packets (\(Int(loss.rounded()))% loss) — check optical modem or ISP.",
                    "外网连接出现明显丢包（\(Int(loss.rounded()))%），建议检查光猫或运营商线路。"
                ),
                DitingPopoverTheme.alertRed
            )
        }
        if let loss = vm.snapshot.wanLossPct, loss >= 3.0 {
            return (
                tr(
                    "Internet upstream has minor packet loss (\(Int(loss.rounded()))%) — calls may stutter.",
                    "外网出现轻微丢包（\(Int(loss.rounded()))%），音视频通话可能偶发卡顿。"
                ),
                DitingPopoverTheme.brandOrange
            )
        }
        if let gw = vm.snapshot.gatewayRttMs, gw >= 35.0 {
            return (
                tr(
                    "High delay to your router (\(Int(gw.rounded())) ms) — local Wi-Fi interference or router load.",
                    "到路由器的内网延迟偏高（\(Int(gw.rounded())) ms），可能受同频干扰或路由器负载影响。"
                ),
                DitingPopoverTheme.brandOrange
            )
        }
        if let wan = vm.snapshot.wanRttMs, wan >= 110.0 {
            return (
                tr(
                    "Internet response is slow (\(Int(wan.rounded())) ms) — router is fine, upstream ISP is congested.",
                    "外网响应偏慢（\(Int(wan.rounded())) ms），内网正常，建议留意运营商网络波动。"
                ),
                DitingPopoverTheme.brandOrange
            )
        }
        if let rssi = vm.snapshot.rssiDbm, rssi <= -74 {
            return (
                tr(
                    "Weak Wi-Fi signal (\(rssi) dBm) — move closer to the router or switch band.",
                    "当前 Wi-Fi 信号偏弱（\(rssi) dBm），建议靠近路由器或切换频段。"
                ),
                DitingPopoverTheme.brandOrange
            )
        }
        return (
            tr(
                "Wi-Fi and internet are working normally.",
                "当前 Wi-Fi 与外网连接流畅。"
            ),
            DitingPopoverTheme.fgSecondary
        )
    }

    @ViewBuilder
    private var liveLinkSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: vm.snapshot.isAssociated ? "wifi" : "wifi.slash")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(
                        vm.snapshot.isAssociated
                            ? DitingPopoverTheme.fgSecondary
                            : DitingPopoverTheme.alertRed
                    )

                wifiAssociationTitleView

                Spacer(minLength: 6)

                if !vm.snapshot.daemonRunning, let rssi = vm.snapshot.rssiDbm {
                    Text("\(String(rssi)) dBm")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(calmRssiColor(rssi))
                }
            }

            if !vm.snapshot.daemonRunning {
                VStack(alignment: .leading, spacing: 9) {
                    Text(tr(
                        "(background monitoring is paused — start daemon for continuous link health and device tracking)",
                        "（后台监测未运行 — 启动守护进程即可开启断网归因与设备核查）"
                    ))
                    .font(.system(size: 11))
                    .italic()
                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    .fixedSize(horizontal: false, vertical: true)

                    HStack(spacing: 10) {
                        PopoverPillButton(
                            title: vm.daemonBusy
                                ? tr("Starting…", "正在启动…")
                                : tr("Start Daemon", "启动守护进程"),
                            symbol: "play.fill",
                            prominent: true,
                            disabled: !vm.cliAvailable || vm.daemonBusy
                        ) {
                            vm.onToggleDaemon?()
                        }

                        quietLoginToggleLink

                        Spacer(minLength: 0)
                    }
                }
            } else {
                let verdict = liveVerdictAndTint
                Text(verdict.text)
                    .font(.system(size: 11.5))
                    .foregroundStyle(verdict.color)
                    .fixedSize(horizontal: false, vertical: true)

                // Single calm monochrome telemetry strip (only degraded metrics take color)
                HStack(spacing: 5) {
                    calmMetricPair(
                        label: tr("Signal", "信号"),
                        value: vm.snapshot.rssiDbm.map { "\($0) dBm" } ?? "—",
                        valueColor: calmRssiColor(vm.snapshot.rssiDbm)
                    )
                    metricDotSeparator
                    calmMetricPair(
                        label: tr("Router", "路由"),
                        value: vm.snapshot.gatewayRttMs.map { String(format: "%.0f ms", $0) } ?? "—",
                        valueColor: calmRttColor(vm.snapshot.gatewayRttMs, warn: 25, bad: 80)
                    )
                    metricDotSeparator
                    calmMetricPair(
                        label: tr("Internet", "外网"),
                        value: compactWanMetricText,
                        valueColor: calmWanColor
                    )
                    Spacer(minLength: 4)
                    Button {
                        vm.toggleDevicesDrawer(filter: .online)
                    } label: {
                        HStack(spacing: 3) {
                            Text(tr("\(vm.snapshot.lanCount) devices", "\(vm.snapshot.lanCount) 台设备"))
                                .font(.system(size: 11, weight: .medium))
                            Image(systemName: (vm.devicesExpanded && vm.devicesFilter == .online) ? "chevron.up" : "chevron.right")
                                .font(.system(size: 8.5, weight: .semibold))
                        }
                        .foregroundStyle(
                            (vm.devicesExpanded && vm.devicesFilter == .online)
                                ? DitingPopoverTheme.brandOrange
                                : DitingPopoverTheme.fgSecondary
                        )
                    }
                    .buttonStyle(.plain)
                    .disabled(!vm.cliAvailable)
                    .help(tr("View active Wi-Fi/LAN devices", "查看当前在线局域网设备"))
                }

                homeUnconfirmedCalloutView
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private var metricDotSeparator: some View {
        Text("·")
            .font(.system(size: 10.5))
            .foregroundStyle(DitingPopoverTheme.fgTertiary)
    }

    private func calmMetricPair(label: String, value: String, valueColor: Color) -> some View {
        HStack(spacing: 3) {
            Text(label)
                .font(.system(size: 10.5))
                .foregroundStyle(DitingPopoverTheme.fgTertiary)
            Text(value)
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .foregroundStyle(valueColor)
        }
        .fixedSize(horizontal: true, vertical: false)
    }

    @ViewBuilder
    private var homeUnconfirmedCalloutView: some View {
        let activeScene = (vm.snapshot.scene ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let isSharedScene = activeScene == "office" || activeScene == "public"
        let rawUnconf = vm.snapshot.weekly?.unconfirmedLanCount ?? 0
        let topList = vm.snapshot.weekly?.topUnconfirmed ?? []
        let unconf = max(rawUnconf, topList.count)

        if !isSharedScene && unconf > 0 {
            let leadName: String? = topList.first.map { dev in
                let cleanId = dev.id.replacingOccurrences(of: "…", with: "..")
                if let alias = dev.alias?.trimmingCharacters(in: .whitespacesAndNewlines), !alias.isEmpty {
                    return alias.replacingOccurrences(of: "…", with: "..")
                }
                if let lbl = dev.label?.trimmingCharacters(in: .whitespacesAndNewlines), !lbl.isEmpty {
                    return lbl.replacingOccurrences(of: "…", with: "..")
                }
                if let vendor = dev.vendor?.trimmingCharacters(in: .whitespacesAndNewlines), !vendor.isEmpty {
                    return vendor
                }
                return cleanId
            }
            let summaryText: String = {
                if let lead = leadName, !lead.isEmpty {
                    if unconf > 1 {
                        return tr(
                            "\(lead) +\(unconf - 1) unreviewed on home Wi-Fi",
                            "\(lead) 等 \(unconf) 台家庭设备尚未确认"
                        )
                    }
                    return tr(
                        "\(lead) is unreviewed on home Wi-Fi",
                        "\(lead) 尚未确认是否为自家设备"
                    )
                }
                return tr(
                    "\(unconf) devices on home Wi-Fi haven't been reviewed yet",
                    "家庭网络中有 \(unconf) 台设备尚未确认归属"
                )
            }()

            Button {
                vm.toggleDevicesDrawer(filter: .unconfirmed)
            } label: {
                HStack(spacing: 6) {
                    Circle()
                        .fill(DitingPopoverTheme.brandOrange)
                        .frame(width: 5.5, height: 5.5)
                    Text(summaryText)
                        .font(.system(size: 11))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    Spacer(minLength: 4)
                    Text(tr("Review", "去核查"))
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(DitingPopoverTheme.brandOrange)
                        .fixedSize(horizontal: true, vertical: false)
                    Image(systemName: (vm.devicesExpanded && vm.devicesFilter == .unconfirmed) ? "chevron.up" : "chevron.right")
                        .font(.system(size: 8.5, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.brandOrange)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgPanel))
            }
            .buttonStyle(.plain)
            .disabled(!vm.cliAvailable)
            .help(tr(
                "Mark recognized household devices so diting only alerts on true newcomers",
                "确认自家已知设备后不再重复提醒，仅在新陌生设备接入时通知"
            ))
        }
    }

    // MARK: Zone 3 — Calm 7-Day Network Stability Summary

    @ViewBuilder
    private var weeklyHealthSection: some View {
        if let w = vm.snapshot.weekly {
            VStack(alignment: .leading, spacing: 7) {
                HStack(spacing: 8) {
                    Text(tr("Past 7 days", "最近 7 天"))
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                        .lineLimit(1)

                    if !w.dailyScores.isEmpty {
                        dailyStabilityBars(w.dailyScores, buckets: w.dailyBuckets)
                    }

                    Spacer(minLength: 4)

                    Button {
                        vm.onCopyWeeklyReport?()
                    } label: {
                        HStack(spacing: 3) {
                            Image(systemName: vm.copiedReport ? "checkmark" : "doc.on.doc")
                                .font(.system(size: 10, weight: .medium))
                            Text(vm.copiedReport ? tr("Copied", "已复制") : tr("Copy report", "复制报告"))
                                .font(.system(size: 11))
                        }
                        .foregroundStyle(vm.copiedReport ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgTertiary)
                    }
                    .buttonStyle(.plain)
                    .disabled(!vm.cliAvailable)
                    .help(tr(
                        "Copy 7-day Markdown network stability report to clipboard",
                        "将最近 7 天网络稳定性 Markdown 报告复制到剪贴板"
                    ))
                }

                Button {
                    vm.toggleHistoryDrawer(preferredCategory: "outages", preferredSince: "7d")
                } label: {
                    HStack(spacing: 5) {
                        if w.outageCount == 0 {
                            Text(String(
                                format: tr(
                                    "No internet drops in 7 days (%.2f%% uptime)",
                                    "近 7 天无断网记录（可用率 %.2f%%）"
                                ),
                                w.uptimePct
                            ))
                            .font(.system(size: 11))
                            .foregroundStyle(DitingPopoverTheme.fgSecondary)
                            .lineLimit(1)
                        } else {
                            Text(String(
                                format: tr(
                                    "%d brief drops (%.1f%% uptime · %d ISP, %d router, %d Wi-Fi)",
                                    "发生 %d 次短暂中断（可用率 %.1f%% · 外网 %d / 路由 %d / Wi-Fi %d）"
                                ),
                                w.outageCount,
                                w.uptimePct,
                                w.wanOutages,
                                w.routerOutages,
                                w.wifiOutages
                            ))
                            .font(.system(size: 11))
                            .foregroundStyle(
                                (vm.historyExpanded && vm.historyCategory == "outages")
                                    ? DitingPopoverTheme.brandOrange
                                    : DitingPopoverTheme.fgPrimary
                            )
                            .lineLimit(1)
                        }
                        Spacer(minLength: 2)
                        Image(systemName: (vm.historyExpanded && vm.historyCategory == "outages") ? "chevron.up" : "chevron.right")
                            .font(.system(size: 8.5, weight: .semibold))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    }
                }
                .buttonStyle(.plain)
                .disabled(!vm.cliAvailable)
                .help(tr(
                    "Click to inspect 7-day outage timestamps, durations, and fault diagnosis",
                    "点击查看最近 7 天每次断网的起止时间、持续时长与故障归因"
                ))

                if let peak = w.peakIssueWindow {
                    Text(tr(
                        "Slowdowns clustered around \(peak)",
                        "网络波动多集中在 \(peak)"
                    ))
                    .font(.system(size: 10.5))
                    .foregroundStyle(DitingPopoverTheme.brandOrange)
                    .lineLimit(1)
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        } else {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Text(tr("Past 7 days", "最近 7 天"))
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                }

                Text(
                    vm.snapshot.daemonRunning
                        ? tr(
                            "(collecting initial 7-day link health and device baseline)",
                            "（正在采集首批 7 天网络稳定性与设备基线）"
                        )
                        : tr(
                            "(no 7-day history yet — start daemon to record link health)",
                            "（暂无 7 天历史数据 — 启动守护进程即可持续记录）"
                        )
                )
                .font(.system(size: 11))
                .italic()
                .foregroundStyle(DitingPopoverTheme.fgTertiary)
                .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
        }
    }

    private func dailyStabilityBars(_ scores: [Int], buckets: [WeeklyDailyBucketItem]) -> some View {
        let tailScores = Array(scores.suffix(7))
        let tailBuckets = Array(buckets.filter { $0.score != nil }.suffix(7))
        return HStack(alignment: .bottom, spacing: 2.5) {
            ForEach(Array(tailScores.enumerated()), id: \.offset) { idx, s in
                let h = max(4.0, CGFloat(s) / 100.0 * 12.0)
                let c: Color = s >= 85
                    ? DitingPopoverTheme.fgSecondary.opacity(0.45)
                    : (s >= 70 ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.alertRed)
                let tip: String = {
                    guard idx < tailBuckets.count else {
                        return tr("Daily stability: \(s)/100", "当日稳定性：\(s)/100")
                    }
                    let b = tailBuckets[idx]
                    return tr(
                        "\(b.date) · \(s)/100 · outages \(b.outages) (\(Int(b.downtimeS.rounded()))s)",
                        "\(b.date) · \(s)/100 · 断网 \(b.outages) 次 (\(Int(b.downtimeS.rounded()))秒)"
                    )
                }()
                RoundedRectangle(cornerRadius: 1)
                    .fill(c)
                    .frame(width: 3.5, height: h)
                    .help(tip)
            }
        }
        .frame(height: 13, alignment: .bottom)
        .padding(.leading, 4)
    }

    // MARK: Zone 2B — Inline Device Review & Trust Drawer

    private var devicesSection: some View {
        let items = vm.filteredDeviceItems
        let unconfTotal = vm.devicesItems.filter { $0.trustState != "confirmed" && !$0.isGateway && !$0.isSelf }.count
        let onlineUnconfCount = vm.devicesItems.filter {
            $0.kind == "lan" && $0.activeNow && $0.trustState != "confirmed" && !$0.isGateway && !$0.isSelf
        }.count
        let onlineTotal = vm.devicesItems.filter { $0.activeNow }.count
        let suspTotal = vm.devicesItems.filter { $0.trustState == "suspicious" }.count

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "shield.checkered")
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.brandOrange)

                Text(tr("Device Review", "设备核查"))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .lineLimit(1)

                Spacer(minLength: 4)

                PopoverIconButton(
                    symbol: "arrow.clockwise",
                    help: tr("Refresh device list", "刷新设备列表"),
                    disabled: !vm.cliAvailable || vm.devicesLoading
                ) {
                    vm.onLoadDevices?()
                }

                PopoverIconButton(
                    symbol: "xmark",
                    help: tr("Close device review", "收起设备核查")
                ) {
                    vm.devicesExpanded = false
                    vm.confirmTrustActive = false
                }
            }

            // Filter chips
            HStack(spacing: 5) {
                deviceFilterChip(.unconfirmed, title: tr("Unconfirmed (\(unconfTotal))", "未确认 (\(unconfTotal))"))
                deviceFilterChip(.online, title: tr("Online (\(onlineTotal))", "在线 (\(onlineTotal))"))
                if suspTotal > 0 || vm.devicesFilter == .suspicious {
                    deviceFilterChip(.suspicious, title: tr("Flagged (\(suspTotal))", "可疑 (\(suspTotal))"))
                }
                deviceFilterChip(.all, title: tr("All (\(vm.devicesItems.count))", "全部 (\(vm.devicesItems.count))"))
                Spacer(minLength: 0)
            }

            // Guidance To-Do banner + 2-click household baseline onboarding
            VStack(alignment: .leading, spacing: 6) {
                Text(tr(
                    "Confirm devices you recognize so diting only warns on genuine newcomers. Flag unknown peers to track them.",
                    "确认自家已知设备后不再重复提醒；遇到陌生终端可标记可疑并前往路由器后台核对 MAC。"
                ))
                .font(.system(size: 10.5))
                .foregroundStyle(DitingPopoverTheme.fgSecondary)
                .fixedSize(horizontal: false, vertical: true)

                if onlineUnconfCount > 0 {
                    HStack(spacing: 6) {
                        PopoverPillButton(
                            title: vm.confirmTrustActive
                                ? tr("Confirm Baseline (\(onlineUnconfCount))", "再次点击确认 (\(onlineUnconfCount))")
                                : tr("Confirm Online (\(onlineUnconfCount))", "确认当前在线 (\(onlineUnconfCount))"),
                            symbol: "checkmark.shield",
                            tint: vm.confirmTrustActive ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.okGreen,
                            disabled: vm.devicesLoading || vm.devicesMutatingKey != nil,
                            helpText: tr(
                                "Mark all currently online LAN devices on this subnet as confirmed household baseline",
                                "将当前子网在线的全部局域网设备一键设为已知家庭基线"
                            )
                        ) {
                            if !vm.confirmTrustActive {
                                vm.confirmTrustActive = true
                            } else {
                                vm.confirmTrustActive = false
                                vm.onTrustActiveDevices?()
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }
            }
            .padding(8)
            .background(
                RoundedRectangle(cornerRadius: 5)
                    .fill(DitingPopoverTheme.bgPanel)
            )

            if vm.devicesLoading && vm.devicesItems.isEmpty {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(tr("Loading device inventory…", "正在加载设备清单…"))
                        .font(.system(size: 11))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else if let err = vm.devicesError, !err.isEmpty {
                Text(err)
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.alertRed)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else if items.isEmpty {
                Text(tr("(no devices in this filter)", "（当前筛选下无设备）"))
                    .font(.system(size: 11))
                    .italic()
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else {
                ScrollView(.vertical, showsIndicators: true) {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(items) { item in
                            deviceReviewRow(item)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 220)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func deviceFilterChip(_ filter: DeviceReviewFilter, title: String) -> some View {
        let selected = vm.devicesFilter == filter
        return Button {
            vm.devicesFilter = filter
            vm.confirmTrustActive = false
        } label: {
            Text(title)
                .font(.system(size: 10.5, weight: selected ? .semibold : .medium))
                .foregroundStyle(selected ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.fgSecondary)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(selected ? DitingPopoverTheme.brandOrange.opacity(0.16) : DitingPopoverTheme.bgPanel)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 4)
                        .strokeBorder(
                            selected ? DitingPopoverTheme.brandOrange.opacity(0.45) : Color.white.opacity(0.07),
                            lineWidth: 1
                        )
                )
        }
        .buttonStyle(.plain)
    }

    private func deviceReviewRow(_ item: DeviceReviewItem) -> some View {
        let isConfirmed = item.trustState == "confirmed"
        let isSuspicious = item.trustState == "suspicious"
        let busy = vm.devicesMutatingKey == item.key
        let statusTag = item.activeNow ? tr("online", "在线") : "\(item.daysSeen)d"
        let statusColor = item.activeNow ? DitingPopoverTheme.fgSecondary : DitingPopoverTheme.fgTertiary

        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Circle()
                    .fill(item.activeNow ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgTertiary)
                    .frame(width: 5.5, height: 5.5)

                Text(item.cleanTitle)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .fixedSize(horizontal: false, vertical: true)

                Spacer(minLength: 4)

                if isSuspicious {
                    Text(tr("Flagged", "已标可疑"))
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.alertRed)
                        .fixedSize(horizontal: true, vertical: false)
                } else if isConfirmed {
                    Text(tr("Known", "已确认"))
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(DitingPopoverTheme.fgTertiary)
                        .fixedSize(horizontal: true, vertical: false)
                } else {
                    Text(statusTag)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(statusColor)
                        .fixedSize(horizontal: true, vertical: false)
                }
            }

            HStack(spacing: 6) {
                let metaParts: [String] = {
                    var p: [String] = []
                    if let ip = item.ip, !ip.isEmpty { p.append(ip) }
                    p.append(item.rawId.replacingOccurrences(of: "…", with: ".."))
                    if let v = item.vendor, !v.isEmpty { p.append(v) }
                    if item.dwellEwmaS >= 60 {
                        p.append(formatWeeklyDwellShort(item.dwellEwmaS))
                    }
                    return p
                }()
                Text(metaParts.joined(separator: " · "))
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let hint = item.todoHint, !hint.isEmpty, !isConfirmed {
                Text(hint.replacingOccurrences(of: "…", with: ".."))
                    .font(.system(size: 10))
                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if !item.isSelf && !item.isGateway {
                HStack(spacing: 6) {
                    if !isConfirmed {
                        PopoverPillButton(
                            title: tr("Confirm", "确认已知"),
                            symbol: "checkmark",
                            tint: DitingPopoverTheme.okGreen,
                            disabled: busy
                        ) {
                            vm.onSetDeviceTrust?(item.key, "trust")
                        }
                    } else {
                        PopoverPillButton(
                            title: tr("Unconfirm", "设回未确认"),
                            symbol: "arrow.uturn.backward",
                            tint: DitingPopoverTheme.fgTertiary,
                            disabled: busy
                        ) {
                            vm.onSetDeviceTrust?(item.key, "reset")
                        }
                    }

                    if !isSuspicious {
                        PopoverPillButton(
                            title: tr("Flag", "标记可疑"),
                            symbol: "flag",
                            tint: DitingPopoverTheme.brandOrange,
                            disabled: busy
                        ) {
                            vm.onSetDeviceTrust?(item.key, "flag")
                        }
                    } else {
                        PopoverPillButton(
                            title: tr("Clear Flag", "取消可疑"),
                            symbol: "flag.slash",
                            tint: DitingPopoverTheme.fgSecondary,
                            disabled: busy
                        ) {
                            vm.onSetDeviceTrust?(item.key, "reset")
                        }
                    }

                    PopoverPillButton(
                        title: vm.copiedDeviceKey == item.key
                            ? tr("Copied", "已复制")
                            : tr("Copy", "复制"),
                        symbol: vm.copiedDeviceKey == item.key ? "checkmark" : "doc.on.doc",
                        tint: vm.copiedDeviceKey == item.key ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgTertiary
                    ) {
                        var parts = [item.cleanTitle]
                        if let ip = item.ip, !ip.isEmpty { parts.append(ip) }
                        parts.append(item.rawId)
                        if let v = item.vendor, !v.isEmpty { parts.append(v) }
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(parts.joined(separator: " · "), forType: .string)
                        vm.copiedDeviceKey = item.key
                        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                            if vm.copiedDeviceKey == item.key {
                                vm.copiedDeviceKey = nil
                            }
                        }
                    }
                    Spacer(minLength: 0)
                }
                .padding(.top, 1)
            }
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgPanel))
        .overlay(
            RoundedRectangle(cornerRadius: 5)
                .strokeBorder(
                    isSuspicious
                        ? DitingPopoverTheme.alertRed.opacity(0.42)
                        : Color.white.opacity(0.07),
                    lineWidth: 1
                )
        )
    }

    // MARK: Zone 3B — Inline Activity & Outage History Drawer

    private var historySection: some View {
        let visibleItems = vm.filteredHistoryItems
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "clock.arrow.circlepath")
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.infoCyan)

                Text(tr("Activity & Outage Log", "历史活动与断网日志"))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .lineLimit(1)

                Spacer(minLength: 4)

                historyWindowPill("24h")
                historyWindowPill("7d")

                PopoverIconButton(
                    symbol: vm.copiedHistory ? "checkmark" : "doc.on.doc",
                    help: vm.copiedHistory
                        ? tr("Copied history Markdown", "已复制历史日志")
                        : tr("Copy history as Markdown", "复制历史日志 Markdown"),
                    active: vm.copiedHistory,
                    disabled: !vm.cliAvailable
                ) {
                    vm.onCopyHistoryMarkdown?(vm.historySince, vm.historyCategory, vm.historySearch)
                }

                PopoverIconButton(
                    symbol: "arrow.clockwise",
                    help: tr("Refresh history", "刷新历史日志"),
                    disabled: !vm.cliAvailable || vm.historyLoading
                ) {
                    vm.onLoadHistory?(vm.historySince, vm.historyCategory)
                }

                PopoverIconButton(
                    symbol: "xmark",
                    help: tr("Close history", "收起历史日志")
                ) {
                    vm.historyExpanded = false
                }
            }

            // Category chips
            HStack(spacing: 5) {
                historyCategoryChip("all", label: tr("All", "全部"))
                historyCategoryChip("outages", label: tr("Outages", "断网"))
                historyCategoryChip("network", label: tr("Network", "网络"))
                historyCategoryChip("devices", label: tr("Devices", "设备"))
                historyCategoryChip("security", label: tr("Security", "安全"))
                Spacer(minLength: 0)
            }

            // Search bar
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                TextField(
                    tr("Filter SSID, IP, MAC, or event", "按 SSID、IP、MAC 或事件过滤"),
                    text: $vm.historySearch
                )
                .textFieldStyle(.plain)
                .font(.system(size: 11))
                .foregroundStyle(DitingPopoverTheme.fgPrimary)

                if !vm.historySearch.isEmpty {
                    Button {
                        vm.historySearch = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 11))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgPanel))
            .overlay(
                RoundedRectangle(cornerRadius: 5)
                    .strokeBorder(Color.white.opacity(0.08), lineWidth: 1)
            )

            if vm.historyLoading && vm.historyItems.isEmpty {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(tr("Loading historical activity…", "正在加载历史记录…"))
                        .font(.system(size: 11))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else if let err = vm.historyError, !err.isEmpty {
                Text(err)
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.alertRed)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else if visibleItems.isEmpty {
                Text(tr("(no historical events in selected window)", "（所选时间与筛选范围内无历史记录）"))
                    .font(.system(size: 11))
                    .italic()
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 6).fill(DitingPopoverTheme.bgPanel))
            } else {
                ScrollView(.vertical, showsIndicators: true) {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(visibleItems) { item in
                            historyEventRow(item)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 220)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func historyWindowPill(_ since: String) -> some View {
        let selected = vm.historySince == since
        return Button {
            vm.selectHistoryFilter(since: since)
        } label: {
            Text(since)
                .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                .foregroundStyle(selected ? DitingPopoverTheme.infoCyan : DitingPopoverTheme.fgTertiary)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(selected ? DitingPopoverTheme.infoCyan.opacity(0.16) : DitingPopoverTheme.bgPanel)
                )
        }
        .buttonStyle(.plain)
    }

    private func historyCategoryChip(_ cat: String, label: String) -> some View {
        let selected = vm.historyCategory == cat
        let countSuffix: String = {
            if let n = vm.historyCounts[cat], n > 0 {
                return " \(n)"
            }
            return ""
        }()
        return Button {
            vm.selectHistoryFilter(category: cat)
        } label: {
            Text("\(label)\(countSuffix)")
                .font(.system(size: 10.5, weight: selected ? .semibold : .medium))
                .foregroundStyle(selected ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.fgSecondary)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .padding(.horizontal, 6)
                .padding(.vertical, 3)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(selected ? DitingPopoverTheme.brandOrange.opacity(0.16) : DitingPopoverTheme.bgPanel)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 4)
                        .strokeBorder(
                            selected ? DitingPopoverTheme.brandOrange.opacity(0.45) : Color.white.opacity(0.07),
                            lineWidth: 1
                        )
                )
        }
        .buttonStyle(.plain)
    }

    private func historyEventRow(_ item: HistoryTimelineItem) -> some View {
        let expanded = vm.historyExpandedItemID == item.id
        let isActionable = (item.severity == "critical" || item.severity == "warn")
        let sevColor: Color = {
            switch item.severity {
            case "critical": return DitingPopoverTheme.alertRed
            case "warn": return DitingPopoverTheme.brandOrange
            default: return DitingPopoverTheme.fgTertiary
            }
        }()

        return VStack(alignment: .leading, spacing: 3) {
            Button {
                vm.historyExpandedItemID = expanded ? nil : item.id
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(sevColor)
                            .frame(width: 6, height: 6)
                        Text(item.shortTimestamp)
                            .font(.system(size: 10, design: .monospaced))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                            .fixedSize(horizontal: true, vertical: false)
                        Text(item.title)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(DitingPopoverTheme.fgPrimary)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 2)
                        Image(systemName: expanded ? "chevron.up" : "chevron.down")
                            .font(.system(size: 8.5, weight: .semibold))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    }
                    if !item.summary.isEmpty {
                        Text(item.summary)
                            .font(.system(size: 10.5))
                            .foregroundStyle(DitingPopoverTheme.fgSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !expanded && isActionable, let todo = item.todo, !todo.isEmpty {
                        Text(todo)
                            .font(.system(size: 10))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if expanded {
                VStack(alignment: .leading, spacing: 4) {
                    if let todo = item.todo, !todo.isEmpty {
                        Text("\(tr("Next step", "处置建议")): \(todo)")
                            .font(.system(size: 10.5))
                            .foregroundStyle(DitingPopoverTheme.brandOrange)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    let techParts: [String] = {
                        var p: [String] = []
                        if let ssid = item.ssid, !ssid.isEmpty { p.append("SSID \(ssid)") }
                        if let gw = item.gatewayIP, !gw.isEmpty { p.append("GW \(gw)") }
                        if let ip = item.ip, !ip.isEmpty { p.append("IP \(ip)") }
                        if let mac = item.mac, !mac.isEmpty { p.append("MAC \(mac)") }
                        if let bssid = item.bssid, !bssid.isEmpty { p.append("BSSID \(bssid)") }
                        if let dur = item.durationS { p.append(String(format: "%.1fs", dur)) }
                        return p
                    }()
                    if !techParts.isEmpty {
                        Text(techParts.joined(separator: " · "))
                            .font(.system(size: 9.5, design: .monospaced))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    HStack(spacing: 6) {
                        PopoverPillButton(
                            title: vm.copiedHistoryItemID == item.id
                                ? tr("Copied", "已复制")
                                : tr("Copy Event", "复制记录"),
                            symbol: vm.copiedHistoryItemID == item.id ? "checkmark" : "doc.on.doc",
                            tint: vm.copiedHistoryItemID == item.id ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgSecondary
                        ) {
                            var lines = ["[\(item.shortTimestamp)] \(item.title)"]
                            if !item.summary.isEmpty { lines.append(item.summary) }
                            if !techParts.isEmpty { lines.append(techParts.joined(separator: " · ")) }
                            if let todo = item.todo, !todo.isEmpty { lines.append(todo) }
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(lines.joined(separator: "\n"), forType: .string)
                            vm.copiedHistoryItemID = item.id
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                                if vm.copiedHistoryItemID == item.id {
                                    vm.copiedHistoryItemID = nil
                                }
                            }
                        }
                        Spacer(minLength: 0)
                    }
                }
                .padding(.top, 2)
            }
        }
        .padding(7)
        .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgPanel))
        .overlay(
            RoundedRectangle(cornerRadius: 5)
                .strokeBorder(Color.white.opacity(0.07), lineWidth: 1)
        )
    }

    // MARK: Zone 4 — Mobile Companion & Native Inline QR Pairing

    private var companionSection: some View {
        let dotColor: Color = {
            guard vm.snapshot.companionPaired else { return DitingPopoverTheme.fgTertiary }
            if vm.snapshot.companionAwaitingScan { return DitingPopoverTheme.brandOrange }
            return DitingPopoverTheme.okGreen
        }()

        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Circle()
                    .fill(dotColor)
                    .frame(width: 7, height: 7)

                VStack(alignment: .leading, spacing: 1) {
                    Text(tr("Mobile Companion", "手机端协同"))
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.fgPrimary)
                        .lineLimit(1)
                    Text(companionSubtitle)
                        .font(.system(size: 10.5))
                        .foregroundStyle(
                            vm.snapshot.companionAwaitingScan
                                ? DitingPopoverTheme.brandOrange
                                : DitingPopoverTheme.fgTertiary
                        )
                        .lineLimit(1)
                }

                Spacer(minLength: 4)

                if vm.snapshot.companionPaired {
                    PopoverPillButton(
                        title: vm.cameraBusy
                            ? tr("Camera…", "授权中…")
                            : (vm.snapshot.cameraEnabled
                                ? tr("Cam On", "相机已开")
                                : tr("Cam Off", "相机已关")),
                        symbol: vm.snapshot.cameraEnabled ? "video.fill" : "video.slash",
                        tint: vm.snapshot.cameraEnabled
                            ? DitingPopoverTheme.fgSecondary
                            : DitingPopoverTheme.fgTertiary,
                        disabled: !vm.cliAvailable || vm.cameraBusy,
                        helpText: tr(
                            "Allow paired phone to request audited live camera previews",
                            "允许已配对手机发起带审计记录的远程实时预览"
                        )
                    ) {
                        vm.onToggleCamera?()
                    }
                }

                PopoverPillButton(
                    title: vm.pairingExpanded
                        ? tr("Hide QR", "收起")
                        : (vm.snapshot.companionPaired
                            ? tr("Show QR", "配对码")
                            : tr("Pair Phone", "扫码配对")),
                    symbol: "qrcode",
                    prominent: !vm.snapshot.companionPaired && !vm.pairingExpanded,
                    active: vm.pairingExpanded,
                    disabled: !vm.cliAvailable || vm.pairingBusy
                ) {
                    vm.togglePairingDrawer()
                }
            }

            if vm.pairingExpanded {
                pairingDrawerView
            }

            if let notice = vm.inlineNotice, !notice.isEmpty {
                Text(notice)
                    .font(.system(size: 11))
                    .foregroundStyle(vm.inlineIsError ? DitingPopoverTheme.alertRed : DitingPopoverTheme.brandOrange)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    @ViewBuilder
    private var pairingDrawerView: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !vm.snapshot.companionPeers.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text(tr("Paired Devices", "已连接手机"))
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    ForEach(vm.snapshot.companionPeers.prefix(3)) { peer in
                        HStack(spacing: 6) {
                            Image(systemName: "iphone")
                                .font(.system(size: 11, weight: .medium))
                                .foregroundStyle(DitingPopoverTheme.okGreen)
                            Text(peer.primaryDisplayName(zh: vm.zh).replacingOccurrences(of: "…", with: ".."))
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(DitingPopoverTheme.fgPrimary)
                                .lineLimit(1)
                            Spacer(minLength: 4)
                            Text(peer.detailLine(zh: vm.zh))
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundStyle(DitingPopoverTheme.fgTertiary)
                                .lineLimit(1)
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 5)
                        .background(RoundedRectangle(cornerRadius: 4).fill(DitingPopoverTheme.bgElevated))
                    }
                }
            }
            if vm.pairingBusy && vm.qrImage == nil {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(tr("Generating encrypted channel…", "正在生成端到端加密配对通道…"))
                        .font(.system(size: 11.5))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                }
                .padding(.vertical, 16)
                .frame(maxWidth: .infinity)
            } else if let qr = vm.qrImage {
                HStack(alignment: .top, spacing: 12) {
                    Image(nsImage: qr)
                        .interpolation(.none)
                        .resizable()
                        .frame(width: 132, height: 132)
                        .padding(8)
                        .background(
                            RoundedRectangle(cornerRadius: 6)
                                .fill(Color.white)
                        )

                    VStack(alignment: .leading, spacing: 8) {
                        relayReachabilityLine

                        Text(tr(
                            "Open diting-mobile → tap top-left listening post header → Pair Mac. Keys stay end-to-end encrypted.",
                            "打开 diting-mobile → 点击左上角节点栏 → 添加 Mac 扫码配对。密钥仅通过此二维码端到端传递。"
                        ))
                        .font(.system(size: 11))
                        .foregroundStyle(DitingPopoverTheme.fgSecondary)
                        .fixedSize(horizontal: false, vertical: true)

                        PopoverPillButton(
                            title: vm.copiedLink
                                ? tr("Link Copied", "已复制配对链接")
                                : tr("Copy Pairing Link", "复制配对链接"),
                            symbol: vm.copiedLink ? "checkmark" : "doc.on.doc",
                            tint: vm.copiedLink ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgPrimary
                        ) {
                            vm.copyPairingURI()
                        }

                        HStack(spacing: 6) {
                            PopoverPillButton(
                                title: vm.confirmRotate
                                    ? tr("Confirm Rotate", "确认换新码")
                                    : tr("Rotate Key", "换新码"),
                                symbol: "arrow.triangle.2.circlepath",
                                tint: vm.confirmRotate ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.fgSecondary,
                                disabled: vm.pairingBusy
                            ) {
                                if !vm.confirmRotate {
                                    vm.confirmRotate = true
                                    vm.confirmUnpair = false
                                } else {
                                    vm.onMintOrRotatePairing?()
                                }
                            }

                            if vm.snapshot.companionPaired {
                                PopoverPillButton(
                                    title: vm.confirmUnpair
                                        ? tr("Confirm Unpair", "确认解绑")
                                        : tr("Unpair", "解绑"),
                                    symbol: "trash",
                                    tint: vm.confirmUnpair ? DitingPopoverTheme.alertRed : DitingPopoverTheme.fgTertiary,
                                    disabled: vm.pairingBusy
                                ) {
                                    if !vm.confirmUnpair {
                                        vm.confirmUnpair = true
                                        vm.confirmRotate = false
                                    } else {
                                        vm.onUnpair?()
                                    }
                                }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                PopoverPillButton(
                    title: tr("Generate Pairing QR", "生成配对二维码"),
                    symbol: "qrcode",
                    prominent: true,
                    disabled: !vm.cliAvailable || vm.pairingBusy
                ) {
                    vm.onMintOrRotatePairing?()
                }
            }
        }
        .padding(10)
        .background(
            RoundedRectangle(cornerRadius: 6)
                .fill(DitingPopoverTheme.bgPanel)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .strokeBorder(DitingPopoverTheme.brandOrange.opacity(0.32), lineWidth: 1)
        )
    }

    @ViewBuilder
    private var relayReachabilityLine: some View {
        switch vm.relayReachability {
        case .reachable:
            HStack(spacing: 5) {
                Circle().fill(DitingPopoverTheme.okGreen).frame(width: 6, height: 6)
                Text(tr("Relay reachable", "云端中继可达"))
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(DitingPopoverTheme.okGreen)
            }
        case .checking:
            HStack(spacing: 5) {
                Circle().fill(DitingPopoverTheme.fgTertiary).frame(width: 6, height: 6)
                Text(tr("Checking relay…", "正在检测中继…"))
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
            }
        case .unreachable:
            HStack(spacing: 5) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 10.5))
                    .foregroundStyle(DitingPopoverTheme.brandOrange)
                Text(tr("Relay unreachable — check network", "中继暂不可达，请检查网络"))
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.brandOrange)
            }
        case .idle:
            EmptyView()
        }
    }

    // MARK: Zone 4B — Inline Room Privacy & Router Checkup Drawer

    private var checkupSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Image(systemName: "shield.lefthalf.filled")
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.brandOrange)

                Text(tr("Security Checkup", "房间隐私与路由体检"))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)

                checkupVerdictBadge

                Spacer(minLength: 4)

                if vm.checkupReport != nil && !vm.checkupRunning {
                    PopoverIconButton(
                        symbol: vm.copiedCheckup ? "checkmark" : "doc.on.doc",
                        help: vm.copiedCheckup
                            ? tr("Copied checkup report", "已复制体检报告")
                            : tr("Copy checkup report", "复制体检报告"),
                        active: vm.copiedCheckup
                    ) {
                        vm.onCopyCheckupReport?()
                    }
                }

                if vm.checkupRunning {
                    PopoverPillButton(
                        title: tr("Cancel", "取消"),
                        symbol: "stop.fill",
                        tint: DitingPopoverTheme.brandOrange
                    ) {
                        vm.cancelCheckup(hideDrawer: false)
                    }
                } else {
                    PopoverPillButton(
                        title: tr("Re-run", "重跑"),
                        symbol: "arrow.clockwise",
                        disabled: !vm.cliAvailable
                    ) {
                        vm.onRunCheckup?()
                    }
                }

                PopoverIconButton(
                    symbol: "xmark",
                    help: vm.checkupRunning
                        ? tr("Cancel checkup", "取消并收起体检")
                        : tr("Hide checkup", "收起体检结果")
                ) {
                    if vm.checkupRunning {
                        vm.cancelCheckup(hideDrawer: true)
                    } else {
                        vm.checkupExpanded = false
                    }
                }
            }

            if vm.checkupRunning {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(tr(
                        "Auditing LAN cameras, Wi-Fi spy-APs, BLE trackers, and router UPnP/DNS (~8s)…",
                        "正在排查局域网摄像设备、可疑直连热点、分离防丢器与路由器 UPnP/DNS（约 8 秒）…"
                    ))
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 6)
                        .fill(DitingPopoverTheme.bgPanel)
                )
            } else if let err = vm.checkupError, !err.isEmpty {
                Text(err)
                    .font(.system(size: 11))
                    .foregroundStyle(DitingPopoverTheme.alertRed)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(
                        RoundedRectangle(cornerRadius: 6)
                            .fill(DitingPopoverTheme.bgPanel)
                    )
            } else if let rep = vm.checkupReport {
                VStack(alignment: .leading, spacing: 6) {
                    checkupPlaneRow(
                        label: tr("LAN Cameras", "局域网摄像设备"),
                        detail: lanCamerasDetailText(rep),
                        status: rep.lanFindings.isEmpty ? (rep.portsProbed ? .ok : .info) : .warn
                    )
                    checkupPlaneRow(
                        label: tr("Wi-Fi Spy-APs", "可疑直连热点"),
                        detail: tr(
                            "\(rep.wifiFindings.count) findings · \(rep.wifiApsScanned) APs",
                            "发现 \(rep.wifiFindings.count) 项 · \(rep.wifiApsScanned) 个热点"
                        ),
                        status: rep.wifiFindings.isEmpty ? (rep.wifiProbed ? .ok : .info) : .warn
                    )
                    checkupPlaneRow(
                        label: tr("BLE Trackers", "分离防丢器与蓝牙"),
                        detail: tr(
                            "\(rep.bleFindings.count) findings · \(rep.bleDevicesScanned) BLE",
                            "发现 \(rep.bleFindings.count) 项 · \(rep.bleDevicesScanned) 个设备"
                        ),
                        status: rep.bleFindings.isEmpty ? (rep.bleProbed ? .ok : .info) : .warn
                    )
                    checkupPlaneRow(
                        label: tr("Router & DNS", "路由器与 DNS 安全"),
                        detail: gatewayAuditDetailText(rep.gateway),
                        status: gatewayAuditStatus(rep.gateway)
                    )

                    let items = rep.allFindings
                    if !items.isEmpty {
                        Rectangle()
                            .fill(DitingPopoverTheme.divider)
                            .frame(height: 1)
                            .padding(.vertical, 2)

                        ViewThatFits(in: .vertical) {
                            checkupFindingsList(items)
                            ScrollView(.vertical, showsIndicators: true) {
                                checkupFindingsList(items)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .frame(height: 220)
                        }
                        .frame(maxHeight: 220)
                    }

                    Text(tr(
                        "(offline SD-card cameras emit no RF traffic — pair with visual check)",
                        "（离线插卡摄像头不发无线信号，请结合肉眼排查）"
                    ))
                    .font(.system(size: 10.5))
                    .italic()
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 2)
                }
                .padding(10)
                .background(
                    RoundedRectangle(cornerRadius: 6)
                        .fill(DitingPopoverTheme.bgPanel)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .strokeBorder(
                            rep.verdict == "findings"
                                ? DitingPopoverTheme.brandOrange.opacity(0.42)
                                : Color.white.opacity(0.08),
                            lineWidth: 1
                        )
                )
            } else if vm.checkupCancelled {
                Text(tr(
                    "(checkup cancelled — click Re-run to scan again)",
                    "（已取消体检 — 点击「重跑」可再次排查）"
                ))
                .font(.system(size: 11))
                .italic()
                .foregroundStyle(DitingPopoverTheme.fgTertiary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 6)
                        .fill(DitingPopoverTheme.bgPanel)
                )
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private enum CheckupRowState {
        case ok
        case warn
        case info
    }

    private func lanCamerasDetailText(_ rep: CheckupReportSnapshot) -> String {
        if rep.lanFindings.isEmpty && rep.knownCamerasCount > 0 {
            return tr(
                "0 unknown · \(rep.knownCamerasCount) known",
                "0 项陌生 · \(rep.knownCamerasCount) 台已知"
            )
        }
        return tr(
            "\(rep.lanFindings.count) findings · \(rep.lanHostsScanned) hosts",
            "发现 \(rep.lanFindings.count) 项 · \(rep.lanHostsScanned) 台主机"
        )
    }

    @ViewBuilder
    private var checkupVerdictBadge: some View {
        if vm.checkupRunning {
            EmptyView()
        } else if let rep = vm.checkupReport {
            let (text, color): (String, Color) = {
                switch rep.verdict {
                case "clear":
                    return (tr("All clear", "未见异常"), DitingPopoverTheme.okGreen)
                case "findings":
                    return (
                        tr("\(rep.totalFindingsCount) to review", "\(rep.totalFindingsCount) 项待核查"),
                        DitingPopoverTheme.brandOrange
                    )
                default:
                    return (tr("Unavailable", "暂不可用"), DitingPopoverTheme.fgTertiary)
                }
            }()
            Text(text)
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(color)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .padding(.leading, 2)
        }
    }

    private func checkupPlaneRow(label: String, detail: String, status: CheckupRowState) -> some View {
        let (icon, color): (String, Color) = {
            switch status {
            case .ok: return ("checkmark.circle.fill", DitingPopoverTheme.okGreen)
            case .warn: return ("exclamationmark.triangle.fill", DitingPopoverTheme.brandOrange)
            case .info: return ("minus.circle", DitingPopoverTheme.fgTertiary)
            }
        }()
        return HStack(spacing: 6) {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(color)
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(DitingPopoverTheme.fgPrimary)
                .lineLimit(1)
            Spacer(minLength: 6)
            Text(detail)
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundStyle(status == .warn ? DitingPopoverTheme.brandOrange : DitingPopoverTheme.fgSecondary)
                .lineLimit(1)
        }
    }

    private func checkupFindingsList(_ items: [CheckupFindingItem]) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(items) { item in
                checkupFindingCard(item)
            }
        }
    }

    private func checkupFindingCard(_ item: CheckupFindingItem) -> some View {
        let lc = item.confidence.lowercased()
        let isHigh = lc == "high"
        let isLow = lc == "low"
        let badgeColor = isHigh
            ? DitingPopoverTheme.alertRed
            : (isLow ? DitingPopoverTheme.fgSecondary : DitingPopoverTheme.brandOrange)
        let badgeLabel = isHigh
            ? tr("High risk", "高风险")
            : (isLow ? tr("Note", "提示") : tr("Review", "需关注"))
        let joinedReasons = item.reasons
            .prefix(3)
            .map { localizeCheckupReason($0, zh: vm.zh) }
            .filter { !$0.isEmpty }
            .joined(separator: " · ")
        let upnpRules: [CheckupUpnpRuleItem] = (item.plane == "gateway")
            ? (vm.checkupReport?.gateway?.upnpRules ?? [])
            : []
        let gwDetails: [CheckupGatewayDetailItem] = (item.plane == "gateway")
            ? (vm.checkupReport?.gateway?.findingsDetail ?? [])
            : []
        let gwIP = (item.plane == "gateway") ? vm.checkupReport?.gateway?.gatewayIP : nil
        let canOpenRouter = isPrivateRouterIPv4(gwIP)

        return VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Circle()
                    .fill(badgeColor)
                    .frame(width: 5.5, height: 5.5)

                Text(badgeLabel)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(badgeColor)
                    .fixedSize(horizontal: true, vertical: false)

                Text(localizeCheckupTitle(item.title, zh: vm.zh).replacingOccurrences(of: "…", with: ".."))
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                    .lineLimit(1)

                if let sub = item.subtitle, !sub.isEmpty {
                    Spacer(minLength: 4)
                    Text(sub)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(DitingPopoverTheme.fgTertiary)
                        .lineLimit(1)
                }
            }
            if !gwDetails.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(gwDetails.prefix(3)) { det in
                        VStack(alignment: .leading, spacing: 1.5) {
                            if !det.title.isEmpty {
                                Text(det.title)
                                    .font(.system(size: 10.5, weight: .medium))
                                    .foregroundStyle(DitingPopoverTheme.fgPrimary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !det.why.isEmpty {
                                Text(det.why)
                                    .font(.system(size: 10))
                                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            if !det.remediation.isEmpty {
                                Text(det.remediation)
                                    .font(.system(size: 10))
                                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
            } else if !joinedReasons.isEmpty {
                Text(joinedReasons)
                    .font(.system(size: 10.5))
                    .foregroundStyle(DitingPopoverTheme.fgSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if !upnpRules.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(upnpRules.prefix(8)) { rule in
                        Text(rule.formattedLine())
                            .font(.system(size: 9.5, design: .monospaced))
                            .foregroundStyle(DitingPopoverTheme.fgSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if upnpRules.count > 8 {
                        Text(tr("+\(upnpRules.count - 8) more UPnP rule(s) in copied report", "其余 \(upnpRules.count - 8) 条规则可点击右上角复制完整报告查看"))
                            .font(.system(size: 9.5))
                            .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    }
                }
                .padding(6)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 4).fill(DitingPopoverTheme.bgElevated))
            }

            if gwDetails.isEmpty {
                Text(checkupNextStepGuidance(for: item, hasUpnpRules: !upnpRules.isEmpty))
                    .font(.system(size: 10))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            checkupFindingActionsRow(item, gwIP: gwIP, canOpenRouter: canOpenRouter, upnpRules: upnpRules)
        }
        .padding(7)
        .background(RoundedRectangle(cornerRadius: 5).fill(DitingPopoverTheme.bgCanvas.opacity(0.65)))
        .overlay(
            RoundedRectangle(cornerRadius: 5)
                .strokeBorder(Color.white.opacity(0.06), lineWidth: 1)
        )
    }

    private func checkupNextStepGuidance(for item: CheckupFindingItem, hasUpnpRules: Bool) -> String {
        switch item.plane {
        case "gateway":
            if hasUpnpRules {
                return tr(
                    "Next step: verify each internal host above; disable UPnP in router admin if external port-forwarding is unneeded.",
                    "处置建议：核对上方映射的内网设备；若无需公网直连，建议进入路由器后台关闭 UPnP。"
                )
            }
            return tr(
                "Next step: close exposed router management ports / NAT-PMP and verify custom DNS settings in router admin.",
                "处置建议：进入路由器管理后台关闭暴露的高危端口或 NAT-PMP，并检查 DNS 设置。"
            )
        case "lan":
            return tr(
                "Next step: confirm if this is your own camera/NAS, or flag it and block its MAC on your router.",
                "处置建议：若属自有监控/NAS 可点确认已知，若不认识请标记可疑并在路由器后台断网排查。"
            )
        case "wifi":
            return tr(
                "Next step: standalone camera hotspot nearby; open TUI Wi-Fi meter to walk closer by RSSI.",
                "处置建议：附近存在独立摄像头直连热点，可打开终端面板根据信号强度走近定位。"
            )
        case "ble":
            return tr(
                "Next step: separated tracker nearby; play sound in system Find My or open TUI BLE meter to locate.",
                "处置建议：检测到离群防丢器信标，可通过系统「查找」播放声音或打开终端按信号定位。"
            )
        default:
            return ""
        }
    }

    @ViewBuilder
    private func checkupFindingActionsRow(
        _ item: CheckupFindingItem,
        gwIP: String?,
        canOpenRouter: Bool,
        upnpRules: [CheckupUpnpRuleItem]
    ) -> some View {
        switch item.plane {
        case "gateway":
            if canOpenRouter || !upnpRules.isEmpty {
                HStack(spacing: 6) {
                    if canOpenRouter, let gwIP {
                        PopoverPillButton(
                            title: tr("Open Router Admin", "打开路由器后台"),
                            symbol: "arrow.up.right.square",
                            tint: DitingPopoverTheme.brandOrange
                        ) {
                            vm.onOpenRouterAdmin?(gwIP)
                        }
                    }
                    if !upnpRules.isEmpty {
                        PopoverPillButton(
                            title: vm.copiedUpnpRules
                                ? tr("Copied Rules", "已复制规则")
                                : tr("Copy Rules", "复制规则"),
                            symbol: vm.copiedUpnpRules ? "checkmark" : "doc.on.doc",
                            tint: vm.copiedUpnpRules ? DitingPopoverTheme.okGreen : DitingPopoverTheme.fgSecondary
                        ) {
                            let text = upnpRules.map { $0.formattedLine() }.joined(separator: "\n")
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(text, forType: .string)
                            vm.copiedUpnpRules = true
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                                vm.copiedUpnpRules = false
                            }
                        }
                    }
                    Spacer(minLength: 0)
                }
            }
        case "lan":
            if let target = item.hostMAC ?? item.hostIP, !target.isEmpty {
                HStack(spacing: 6) {
                    PopoverPillButton(
                        title: tr("Confirm Known", "确认已知"),
                        symbol: "checkmark",
                        tint: DitingPopoverTheme.okGreen,
                        disabled: !vm.cliAvailable
                    ) {
                        vm.onSetDeviceTrust?(target, "trust")
                    }
                    PopoverPillButton(
                        title: tr("Flag", "标记可疑"),
                        symbol: "flag",
                        tint: DitingPopoverTheme.brandOrange,
                        disabled: !vm.cliAvailable
                    ) {
                        vm.onSetDeviceTrust?(target, "flag")
                    }
                    Spacer(minLength: 0)
                }
            }
        case "wifi", "ble":
            HStack(spacing: 6) {
                PopoverPillButton(
                    title: tr("Locate in TUI", "打开终端定位"),
                    symbol: "terminal",
                    tint: DitingPopoverTheme.infoCyan,
                    disabled: !vm.cliAvailable
                ) {
                    vm.onOpenTUI?()
                }
                Spacer(minLength: 0)
            }
        default:
            EmptyView()
        }
    }

    private func gatewayAuditStatus(_ gw: CheckupGatewaySnapshot?) -> CheckupRowState {
        guard let gw else { return .info }
        switch gw.verdict {
        case "clear": return .ok
        case "findings": return .warn
        default: return .info
        }
    }

    private func gatewayAuditDetailText(_ gw: CheckupGatewaySnapshot?) -> String {
        guard let gw else { return tr("unavailable", "未获取") }
        switch gw.verdict {
        case "clear":
            return tr("clear · UPnP/DNS OK", "安全 · 无端口/DNS异常")
        case "findings":
            var parts: [String] = []
            if !gw.riskyPorts.isEmpty {
                let p = gw.riskyPorts.prefix(3).map(String.init).joined(separator: ",")
                parts.append(tr("ports \(p)", "端口 \(p)"))
            }
            if gw.upnpCount > 0 {
                parts.append(tr("UPnP \(gw.upnpCount)", "UPnP \(gw.upnpCount) 条"))
            }
            if gw.natPmpEnabled {
                parts.append("NAT-PMP")
            }
            if gw.dnsHijacked {
                parts.append(tr("DNS hijack", "DNS 劫持"))
            }
            return parts.isEmpty
                ? tr("\(max(1, gw.findings.count)) finding(s)", "\(max(1, gw.findings.count)) 项风险")
                : parts.joined(separator: " · ")
        default:
            return tr("unavailable", "未获取")
        }
    }

    // MARK: Zone 5 — Pinned Action Footer (symmetrical 10pt vertical padding)

    private var footerBar: some View {
        HStack(spacing: 6) {
            PopoverPillButton(
                title: tr("TUI", "终端面板"),
                symbol: "terminal",
                disabled: !vm.cliAvailable,
                helpText: tr("Open engineer TUI dashboard in Terminal", "在终端中打开工程师 TUI 实时面板")
            ) {
                vm.onOpenTUI?()
            }

            PopoverPillButton(
                title: tr("History", "历史"),
                symbol: "clock.arrow.circlepath",
                active: vm.historyExpanded,
                disabled: !vm.cliAvailable,
                helpText: tr(
                    "Browse historical outages, network, device & security activity",
                    "浏览历史断网、网络波动、设备上下线与安全告警日志"
                )
            ) {
                vm.toggleHistoryDrawer()
            }

            PopoverPillButton(
                title: vm.checkupRunning
                    ? tr("Checking…", "体检中…")
                    : tr("Checkup", "隐私体检"),
                symbol: "shield.lefthalf.filled",
                active: vm.checkupExpanded || vm.checkupRunning,
                disabled: !vm.cliAvailable,
                helpText: tr(
                    "Run inline room privacy & router security checkup right here",
                    "在菜单栏内直接运行房间隐私与路由器安全体检"
                )
            ) {
                vm.toggleCheckupDrawer()
            }

            Spacer(minLength: 4)

            if !vm.snapshot.version.isEmpty {
                Text("v\(vm.snapshot.version)")
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundStyle(DitingPopoverTheme.fgTertiary)
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
            }

            PopoverIconButton(
                symbol: "lock.shield",
                help: tr("macOS Permissions Setup…", "macOS 权限设置…")
            ) {
                vm.onOpenPermissions?()
            }

            PopoverIconButton(
                symbol: "power",
                help: tr("Quit diting menu bar", "退出菜单栏")
            ) {
                vm.onQuit?()
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(DitingPopoverTheme.bgPanel)
    }

    // MARK: Formatting Helpers

    private var companionSubtitle: String {
        guard vm.snapshot.companionPaired else {
            return tr("Not paired · pair to view Mac remotely", "未配对 · 扫码即可在手机查看此 Mac")
        }
        if let primary = vm.snapshot.companionPeers.first {
            var parts: [String] = [primary.primaryDisplayName(zh: vm.zh).replacingOccurrences(of: "…", with: "..")]
            if let v = primary.compactVersionBadge() {
                parts.append(v)
            }
            if let age = formatRelativeAgeShort(primary.lastSeen, zh: vm.zh) {
                parts.append(age)
            }
            if vm.snapshot.companionPeers.count > 1 {
                parts.append("+\(vm.snapshot.companionPeers.count - 1)")
            }
            return parts.joined(separator: " · ")
        }
        if vm.snapshot.companionAwaitingScan {
            if let raw = vm.snapshot.companionRelayURL,
               let host = URL(string: raw)?.host, !host.isEmpty {
                return tr("Awaiting phone scan · \(host)", "等待手机扫码连接 · \(host)")
            }
            return tr("Awaiting phone QR scan", "等待手机扫码完成连接")
        }
        if let raw = vm.snapshot.companionRelayURL,
           let host = URL(string: raw)?.host, !host.isEmpty {
            return tr("Paired · \(host)", "已配对 · \(host)")
        }
        return tr("Paired · E2E encrypted", "已配对 · 端到端加密")
    }

    private func localizedScene(_ sc: String) -> String {
        switch sc.lowercased() {
        case "home": return vm.zh ? "家庭" : "Home"
        case "office": return vm.zh ? "办公" : "Office"
        case "public": return vm.zh ? "公共" : "Public"
        case "audit": return vm.zh ? "排查" : "Audit"
        default: return sc
        }
    }

    private var compactWanMetricText: String {
        if let rtt = vm.snapshot.wanRttMs {
            if let loss = vm.snapshot.wanLossPct, loss >= 1.0 {
                return String(format: "%.0fms · %.0f%%", rtt, loss)
            }
            return String(format: "%.0f ms", rtt)
        }
        if let loss = vm.snapshot.wanLossPct, loss >= 50.0 {
            return tr("down", "断流")
        }
        return "—"
    }

    private var calmWanColor: Color {
        if let loss = vm.snapshot.wanLossPct, loss >= 20.0 {
            return DitingPopoverTheme.alertRed
        }
        if let loss = vm.snapshot.wanLossPct, loss >= 2.0 {
            return DitingPopoverTheme.brandOrange
        }
        return calmRttColor(vm.snapshot.wanRttMs, warn: 60, bad: 150)
    }

    private func calmRssiColor(_ rssi: Int?) -> Color {
        guard let rssi else { return DitingPopoverTheme.fgTertiary }
        if rssi >= -70 { return DitingPopoverTheme.fgSecondary }
        if rssi >= -78 { return DitingPopoverTheme.brandOrange }
        return DitingPopoverTheme.alertRed
    }

    private func calmRttColor(_ rtt: Double?, warn: Double, bad: Double) -> Color {
        guard let rtt else { return DitingPopoverTheme.fgTertiary }
        if rtt < warn { return DitingPopoverTheme.fgSecondary }
        if rtt < bad { return DitingPopoverTheme.brandOrange }
        return DitingPopoverTheme.alertRed
    }
}
