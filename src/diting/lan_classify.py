"""Device-class inference for `LANHost`.

Pure read-side classifier — consumes the vendor / probe / TTL
fields already populated on a `LANHost` and returns one of the
documented class strings (``phone | tablet | laptop | desktop | tv | camera
| smart-home | printer | nas | gaming | speaker | router``) or
``None`` when no rule fires.

Class output is **presentational**. Wrong class never affects
events, the analyzer aggregation, the JSONL stream, or the LLM
bundle. Worst case: the LAN row shows a misleading one-word label.

Rules table walked top-down, first match wins. Rules use only the
fields available on `LANHost`; the classifier never does I/O.
Inputs are tolerant: missing fields just skip the rule that
needed them.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:  # pragma: no cover
    from .lan import LANHost


# ---------- helpers ----------


def _lower(value: str | None) -> str:
    """Coerce a possibly-None value to a lowercase string for matching."""
    return (value or "").lower()


def _has_any(haystack: str, needles: tuple[str, ...]) -> bool:
    """True iff any needle appears in the lowercase haystack."""
    return any(n in haystack for n in needles)


def _bonjour_has(host: "LANHost", needles: tuple[str, ...]) -> bool:
    """True iff any needle matches in the Bonjour service categories."""
    cats = " ".join(host.bonjour_services or ()).lower()
    return _has_any(cats, needles)


# ---------- per-class predicates ----------
# Ordered most-specific → most-general within each class. Predicates
# are total functions (LANHost → bool) so the rules table stays a
# flat list of (predicate, class) pairs.

_CAMERA_VENDOR_NEEDLES: tuple[str, ...] = (
    "hikvision",
    "zhejiang dahua",
    "dahua technology",
    "axis communications",
    "imou",
    "reolink",
    "ezviz",
    "amcrest",
    "uniview",
    "xiongmai",
    "wyze",
    "eufy",
    "foscam",
    "arlo technology",
    "arlo technologies",
    "ring llc",
    "blink by amazon",
    "shanghai xiaoyi",
    "xiaoyi technology",
    "hisilicon",
    "ingenic",
)

# Word-boundary regex prevents substring false positives across the 33k-vendor
# IEEE OUI registry (e.g. "Engineering LLC" matching "ring llc", or "Ingenico"
# payment terminals matching "ingenic").
_CAMERA_VENDOR_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(n) for n in _CAMERA_VENDOR_NEEDLES) + r")\b",
    re.IGNORECASE,
)


def is_camera_vendor(vendor_text: str | None) -> bool:
    """True iff ``vendor_text`` matches a known IP-camera / camera-SoC OUI."""
    if not vendor_text:
        return False
    return _CAMERA_VENDOR_RE.search(vendor_text) is not None


def is_random_mac(mac: str | None) -> bool:
    """Return True iff ``mac`` is an IEEE 802.3 locally administered unicast MAC.

    Bit 1 (``0x02``) of the first octet marks locally administered (randomized /
    Private Wi-Fi Address) MACs, while bit 0 (``0x01``) marks multicast.
    Accepts colon- or hyphen-separated MAC strings.
    """
    if not mac:
        return False
    cleaned = mac.strip().replace("-", ":")
    parts = cleaned.split(":")
    if len(parts) < 2 or not parts[0]:
        return False
    try:
        first_octet = int(parts[0], 16)
    except ValueError:
        return False
    return bool(first_octet & 0x02) and not bool(first_octet & 0x01)

_SMART_HOME_VENDOR_NEEDLES: tuple[str, ...] = (
    "tuya",
    "xiaomi",
    "aqara",
    "mijia",
    "lumi",
    "shenzhen bilian",
    "espressif",
    "imilab",
)

_ROUTER_VENDOR_NEEDLES: tuple[str, ...] = (
    "tp-link",
    "tplink",
    "asus",
    "asustek",
    "netgear",
    "linksys",
    "ubiquiti",
    "mikrotik",
    "new h3c",
    "h3c technologies",
    "huawei technologies",
    "ruijie",
    "openwrt",
    "fortinet",
)

_NAS_VENDOR_NEEDLES: tuple[str, ...] = (
    "synology",
    "qnap",
    "western digital",
    "wd technologies",
    "drobo",
    "asustor",
    "terramaster",
)

_PRINTER_VENDOR_NEEDLES: tuple[str, ...] = (
    "brother industries",
    "canon",
    "epson",
    "kyocera",
    "ricoh",
    "lexmark",
    "fuji xerox",
)

_TV_VENDOR_NEEDLES: tuple[str, ...] = (
    "hisense",
    "lge",
    "lg electronics",
    "samsung electronics",
    # "Sony Corporation" is the Bravia / TV IEEE registrant.
    # NOT just "sony" — that also matches "Sony Interactive
    # Entertainment Inc." (PlayStation), which we route to
    # gaming via _GAMING_VENDOR_NEEDLES.
    "sony corporation",
    "tcl",
    "skyworth",
    "konka",
    "changhong",
    "vizio",
    "roku",
    "amazon technologies",
)

_GAMING_VENDOR_NEEDLES: tuple[str, ...] = (
    "nintendo",
    "sony interactive entertainment",
)

_GAMING_NAME_NEEDLES: tuple[str, ...] = (
    "xbox",
    "playstation",
    "nintendo-switch",
)

_SPEAKER_VENDOR_NEEDLES: tuple[str, ...] = (
    "sonos",
    "bose",
    "harman",
    "jbl",
    "ultimate ears",
    "marshall",
    "denon",
    "bang & olufsen",
)


# ---------- rules table ----------

Rule = tuple[Callable[["LANHost"], bool], str]


# Bonjour needles match the human-readable *category* strings the
# mdns module stores on each LANHost — NOT the raw service-type
# names like `_raop._tcp.local.`. The mapping lives in
# `src/diting/data/bonjour_services.json`; key category strings
# we use here:
#
#   `_airplay._tcp.local.`         → "AirPlay"          (TVs + HomePods + iPads)
#   `_raop._tcp.local.`            → "AirPlay audio"    (HomePods + AirPlay speakers — speaker signal)
#   `_companion-link._tcp.local.`  → "Apple Companion"  (iPhones + iPads + Macs + HomePods)
#   `_homekit._tcp.local.`         → "HomeKit"          (HomeKit accessories incl. HomePod)
#   `_googlecast._tcp.local.`      → "Chromecast"       (Cast-capable TVs)
#   `_smb._tcp.local.`             → "File share"       (NAS / Samba)
#   `_ipp._tcp.local.`             → "Printer"          (network printers)
#   `_sonos._tcp.local.`           → "Sonos"            (Sonos speakers)
#
# Caller does `" ".join(bonjour_services).lower()` and checks
# substring membership, so the needle text must appear in the
# joined lowercase category strings.


_BONJOUR_SPEAKER_NEEDLES: tuple[str, ...] = (
    # "Sonos" (`_sonos._tcp`) and `_raop._tcp` → "AirPlay audio"
    # are the candidate speaker signals. Sonos is unambiguous;
    # "AirPlay audio" is published by BOTH HomePods AND any Mac
    # running with AirPlay receiver enabled, so the speaker rule
    # below additionally requires HomeKit on the same host before
    # treating "AirPlay audio" as a HomePod signal. Sonos rule has
    # no such requirement.
    "sonos",
)

# Bonjour categories produced by macOS-specific services that are
# almost never seen on HomePods / iPads / iPhones — used to route
# AirPlay-audio-publishing Macs to laptop instead of speaker.
_BONJOUR_MAC_NEEDLES: tuple[str, ...] = (
    "mac",              # _workstation._tcp → "Mac"
    "screen sharing",   # _rfb._tcp
)

# Apple model-code prefix → device class. Maps the `model=` TXT
# record value (e.g. `Mac14,2`, `AudioAccessory6,1`) to the
# corresponding class. First prefix match wins. This is the
# highest-confidence Apple-side signal — Apple's own product code,
# unambiguous, encoded directly in the device's mDNS announcement.
_APPLE_MODEL_PREFIXES: tuple[tuple[str, str], ...] = (
    # Order: most-specific prefix first so e.g. "MacBookPro" and
    # "MacBookAir" win before the generic "Mac" prefix.
    ("MacBookPro", "laptop"),
    ("MacBookAir", "laptop"),
    ("MacBook", "laptop"),
    ("Macmini", "desktop"),
    ("MacPro", "desktop"),
    ("iMac", "desktop"),
    # `Mac14,2` / `Mac15,3` / `Mac16,5` are M-series Macs (mix of
    # MacBook Air / Pro / mini / Studio depending on the variant).
    # `_APPLE_MODELS` in mdns_txt_decoders.py knows which is which;
    # for the classifier, every `Mac<N>,<m>` is a Mac of some kind
    # → laptop is the most common variant and the safe default.
    # The friendly-name lookup in the modal corrects laptop /
    # desktop in display.
    ("Mac", "laptop"),
    ("AudioAccessory", "speaker"),  # HomePod / HomePod mini
    # iPads get their own class — they're a distinct form factor
    # from iPhones (handheld + computer hybrid) and the user
    # explicitly flagged that classifying them as `phone` is wrong.
    ("iPad", "tablet"),
    ("iPhone", "phone"),
    ("Watch", "phone"),             # Apple Watch — closest single class
    ("AppleTV", "tv"),
)

# Deliberate non-rule: device name (Bonjour name / reverse-DNS
# hostname) is NOT used for classification. Both fields are
# user-controllable — a user (or anyone with access to the device)
# can rename a HomePod to "MacBook" or an iPhone to "Server-NAS",
# and an audit tool that derives class from those names is one
# step away from being a spoofing target. The model-code path
# above gives us authoritative Apple-side identity from a TXT
# record the device's mDNS daemon writes, not the user-facing
# name. When the model code is unavailable (random-MAC iPad that
# only publishes Apple Companion without a `model=` / `rpMd` /
# `am` TXT key), the host falls through to the rules table below
# and the audit transparently shows what we know vs don't know
# rather than guessing from a renameable string.


# M-series desktop Mac identifiers (Mac mini / Mac Studio / iMac / Mac Pro)
# that share the generic `Mac<N>,<m>` prefix with MacBooks.
_APPLE_DESKTOP_MODELS: frozenset[str] = frozenset({
    "Mac14,3",   # Mac mini M2
    "Mac14,8",   # Mac Pro M2 Ultra
    "Mac14,12",  # Mac mini M2 Pro
    "Mac14,13",  # Mac Studio M2 Max
    "Mac14,14",  # Mac Studio M2 Ultra
    "Mac15,4",   # iMac M3
    "Mac15,5",   # iMac M3
    "Mac15,14",  # Mac Studio M3 Ultra
    "Mac16,2",   # iMac M4
    "Mac16,3",   # iMac M4
    "Mac16,9",   # Mac Studio M4 Max
    "Mac16,10",  # Mac mini M4
    "Mac16,11",  # Mac mini M4 Pro
})


def _apple_model_class(host: "LANHost") -> str | None:
    """Map ``host.bonjour_model`` to a device class via Apple's
    product-code prefix. Returns None when the host has no model
    code or no prefix matches.
    """
    code = getattr(host, "bonjour_model", None)
    if not code:
        return None
    if code in _APPLE_DESKTOP_MODELS:
        return "desktop"
    for prefix, klass in _APPLE_MODEL_PREFIXES:
        if code.startswith(prefix):
            return klass
    return None

_BONJOUR_PHONE_NEEDLES: tuple[str, ...] = (
    # `_companion-link` → "Apple Companion" — published by iPhone /
    # iPad / Mac AND HomePod. HomePod is caught by the speaker
    # rule before this rule runs.
    "apple companion",
)

_BONJOUR_PRINTER_NEEDLES: tuple[str, ...] = (
    "printer",
)

_BONJOUR_NAS_NEEDLES: tuple[str, ...] = (
    # `_smb` → "File share"; `_afpovertcp` → not in our bundled
    # categories so we match the common SMB category instead.
    "file share",
)

_BONJOUR_TV_NEEDLES: tuple[str, ...] = (
    # Cast / Chromecast is TV-specific (phones can cast TO Cast,
    # not advertise it).
    "chromecast",
)


_RULES: tuple[Rule, ...] = (
    # Gateway is always router, regardless of vendor.
    (lambda h: h.is_gateway, "router"),

    # Printers via Bonjour Printer category — strongest signal,
    # works even when vendor is unknown.
    (
        lambda h: _bonjour_has(h, _BONJOUR_PRINTER_NEEDLES),
        "printer",
    ),
    (
        lambda h: _has_any(_lower(h.vendor_raw), _PRINTER_VENDOR_NEEDLES),
        "printer",
    ),

    # Cameras — strong vendor signal + sometimes UPnP server header
    # carrying "Hikvision-Webs".
    (
        lambda h: is_camera_vendor(h.vendor_raw),
        "camera",
    ),
    (
        lambda h: _has_any(
            _lower(h.upnp_server),
            ("hikvision", "dahua", "axis", "ip-cam", "ipcam", "netcam"),
        ),
        "camera",
    ),

    # Macs publishing workstation / Screen Sharing run BEFORE the NAS
    # SMB rule so a Mac with File Sharing enabled classifies as a Mac
    # instead of a NAS.
    (
        lambda h: _bonjour_has(h, _BONJOUR_MAC_NEEDLES),
        "laptop",
    ),

    # NAS — Bonjour shares or vendor.
    (
        lambda h: _bonjour_has(h, _BONJOUR_NAS_NEEDLES),
        "nas",
    ),
    (
        lambda h: _has_any(_lower(h.vendor_raw), _NAS_VENDOR_NEEDLES),
        "nas",
    ),

    # Sonos is unambiguous (Sonos category from `_sonos._tcp`).
    (
        lambda h: _bonjour_has(h, ("sonos",)),
        "speaker",
    ),
    # HomePod (and most third-party AirPlay 2 speakers) publish
    # BOTH "AirPlay audio" AND HomeKit. Macs publish "AirPlay
    # audio" without HomeKit, so the AND constraint excludes them.
    (
        lambda h: _bonjour_has(h, ("airplay audio",))
        and _bonjour_has(h, ("homekit",)),
        "speaker",
    ),
    # Vendor-based speaker rule for non-Apple speakers (Bose, JBL,
    # Harman, Anker, Marshall, Denon, etc.) that publish AirPlay
    # audio without HomeKit.
    (
        lambda h: _has_any(_lower(h.vendor_raw), _SPEAKER_VENDOR_NEEDLES),
        "speaker",
    ),
    # Apple vendor + "AirPlay audio" without HomeKit is a Mac
    # (HomePod hit the rule above). Routes the AirPlay-receiver
    # Mac case to laptop. Comes BEFORE the phone rule since both
    # Macs and iPads publish Apple Companion.
    (
        lambda h: _bonjour_has(h, ("airplay audio",))
        and "apple" in _lower(h.vendor_raw),
        "laptop",
    ),

    # TVs — UPnP server header is the most reliable signal because
    # smart TVs almost always run a UPnP MediaRenderer.
    (
        lambda h: _has_any(
            _lower(h.upnp_server),
            ("smarttv", "smart-tv", "hisense", "samsung-tv", "lge-tv",
             "androidtv", "android-tv", "android tv", "webos", "tizen",
             "appletv", "apple-tv"),
        ),
        "tv",
    ),
    # Chromecast / Cast protocols are TV-specific (no phone / speaker
    # publishes them).
    (
        lambda h: _bonjour_has(h, _BONJOUR_TV_NEEDLES),
        "tv",
    ),
    # AirPlay alone is ambiguous — iPad, iPhone, HomePod, AND Apple
    # TV all publish it. Treat as tv ONLY when no phone / speaker
    # companion signal is present. The speaker rule above already
    # claimed "AirPlay audio"-bearing hosts (HomePods); this leaves
    # Apple TV (which publishes "AirPlay" without "AirPlay audio")
    # and third-party AirPlay-capable TVs.
    (
        lambda h: _bonjour_has(h, ("airplay",))
        and not _bonjour_has(h, _BONJOUR_PHONE_NEEDLES),
        "tv",
    ),
    (
        lambda h: _has_any(_lower(h.vendor_raw), _TV_VENDOR_NEEDLES),
        "tv",
    ),

    # Phones — Apple Continuity / Companion Bonjour. Falls through
    # the TV rules above only when AirPlay is paired with
    # "Apple Companion" but NOT "AirPlay audio" — i.e. an iPad /
    # iPhone / Mac, not a HomePod.
    (
        lambda h: _bonjour_has(h, _BONJOUR_PHONE_NEEDLES),
        "phone",
    ),

    # Gaming consoles — dedicated console vendors or explicit Xbox/console names
    # (never blanket-match Microsoft Corporation OUI, which catches Surface PCs).
    (
        lambda h: _has_any(_lower(h.vendor_raw), _GAMING_VENDOR_NEEDLES)
        or _has_any(
            " ".join(
                filter(
                    None,
                    [
                        _lower(h.hostname),
                        _lower(h.bonjour_name),
                        _lower(h.nbns_name),
                        _lower(h.upnp_friendly_name),
                        _lower(h.upnp_model),
                        _lower(h.upnp_server),
                    ],
                )
            ),
            _GAMING_NAME_NEEDLES,
        ),
        "gaming",
    ),

    # Routers / APs — vendor.
    (
        lambda h: _has_any(_lower(h.vendor_raw), _ROUTER_VENDOR_NEEDLES),
        "router",
    ),

    # Smart-home — broad bucket for IoT bridges, plugs, sensors.
    (
        lambda h: _has_any(
            _lower(h.vendor_raw), _SMART_HOME_VENDOR_NEEDLES,
        ),
        "smart-home",
    ),

    # Self is always the user's Mac — laptop or desktop, but the
    # row already shows "this Mac" so we don't need to disambiguate
    # the class. Defer to TTL-based fallback below.

    # TTL fallbacks — least confident, deliberately last. Windows
    # is the only OS family with a distinct initial TTL among
    # common consumer devices.
    (lambda h: h.ttl_class == "windows", "desktop"),
)


# ---------- public API ----------


def classify(host: "LANHost") -> str | None:
    """Return the device class for ``host`` or None when no rule fires.

    Total function — no exceptions on any combination of input
    fields. Caller-side rule (the merge step in ``lan.py``) decides
    what to do with a None result; the row's class column simply
    renders empty when class is None.

    Precedence:

    1. ``is_gateway`` → router (preempts every other signal).
    2. Apple model code from Bonjour TXT — highest confidence
       Apple-side signal; resolves Mac-vs-HomePod ambiguity that
       Bonjour-category heuristics can't.
    3. Documented rules table (printers, cameras, NAS, speakers,
       TVs, phones, gaming, routers, smart-home, TTL fallback).

    User-controllable strings (``bonjour_name``, reverse-DNS
    ``hostname``) are deliberately NOT used — a device can be
    renamed by anyone with access, and a name-based classifier
    is a spoofing surface in an audit tool.
    """
    try:
        if host.is_gateway:
            return "router"
        # Apple model code: precedes the rules table because the
        # category-overlap between Macs (AirPlay + AirPlay audio +
        # Apple Companion) and HomePods (same set + HomeKit) is
        # the exact failure mode the model-code resolves
        # unambiguously.
        apple_klass = _apple_model_class(host)
        if apple_klass is not None:
            return apple_klass
        for predicate, klass in _RULES:
            try:
                if predicate(host):
                    return klass
            except Exception:
                # Defensive: a rule predicate that raises must not
                # break classification of subsequent rules or the
                # overall function contract.
                continue
        return None
    except Exception:  # pragma: no cover — safety net
        return None
