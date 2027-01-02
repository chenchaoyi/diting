// APNs token-based push from the Worker. The push is a content-free
// doorbell: a generic localizable alert plus the channel id and an
// optional coarse category. No real identifier (BSSID / SSID / device /
// IP) ever appears — the consumer pulls + decrypts and assembles the
// real notification text locally.

let _cachedJwt = null; // { token, iat, keyId }

function b64url(bytes) {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function b64urlStr(str) {
  return b64url(new TextEncoder().encode(str));
}

function pemToDer(pem) {
  const body = pem
    .replace(/-----BEGIN [^-]+-----/, "")
    .replace(/-----END [^-]+-----/, "")
    .replace(/\s+/g, "");
  const raw = atob(body);
  const der = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) der[i] = raw.charCodeAt(i);
  return der.buffer;
}

// Sign (and cache ~50 min) the APNs provider JWT (ES256 / P-256).
async function providerJwt(env) {
  const now = Math.floor(Date.now() / 1000);
  const cacheKey = `${env.APNS_TEAM_ID || ""}:${env.APNS_KEY_ID || ""}`;
  if (
    _cachedJwt &&
    _cachedJwt.cacheKey === cacheKey &&
    now - _cachedJwt.iat < 3000
  ) {
    return _cachedJwt.token;
  }
  const header = b64urlStr(JSON.stringify({ alg: "ES256", kid: env.APNS_KEY_ID }));
  const claims = b64urlStr(JSON.stringify({ iss: env.APNS_TEAM_ID, iat: now }));
  const signingInput = `${header}.${claims}`;
  const key = await crypto.subtle.importKey(
    "pkcs8",
    pemToDer(env.APNS_KEY),
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"],
  );
  // WebCrypto ECDSA returns the raw r||s concatenation JOSE expects.
  const sig = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    key,
    new TextEncoder().encode(signingInput),
  );
  const jwt = `${signingInput}.${b64url(new Uint8Array(sig))}`;
  _cachedJwt = { token: jwt, iat: now, cacheKey };
  return jwt;
}

const HUMAN_CATEGORY_FALLBACKS = {
  insight: "Security or network check alert",
  lan: "Home Wi-Fi device update",
  link: "Wi-Fi or internet connection update",
  ble: "Nearby Bluetooth device update",
  bonjour: "Local network service update",
  env: "Wireless signal update",
};

/** Doorbell payload. `detail` (optional, cleartext) is a short
 * human-readable summary of the event composed by the producer — shown
 * directly so the notification is useful at a glance. When absent the
 * push falls back to a human-readable category notice (never raw enum
 * tokens like `New lan activity`). `mutable-content: 1` lets an iOS
 * Notification Service Extension decrypt the real event locally on the
 * device before lock-screen display. */
export function buildPushPayload(channel, category, detail, opts = {}) {
  const data = { ch: channel };
  if (category) data.c = category;
  if (Number.isSafeInteger(opts.seq) && opts.seq >= 1) data.seq = opts.seq;
  const rawDetail = typeof detail === "string" ? detail.trim() : "";
  const detailChars = Array.from(rawDetail);
  const clippedDetail =
    detailChars.length > 256 ? `${detailChars.slice(0, 255).join("")}…` : rawDetail;
  const fallbackBody =
    (category && HUMAN_CATEGORY_FALLBACKS[category]) || "New network update";
  const body = clippedDetail || fallbackBody;
  const timeSensitive = Boolean(opts.critical);
  return {
    aps: {
      alert: { title: "diting", body },
      sound: "default",
      "mutable-content": 1,
      "interruption-level": timeSensitive ? "time-sensitive" : "active",
    },
    ...data,
  };
}

const DEVICE_TOKEN_RE = /^[0-9a-fA-F]{64,200}$/;
const STALE_TOKEN_REASONS = new Set([
  "BadDeviceToken",
  "Unregistered",
  "DeviceTokenNotForTopic",
]);

/** Raw APNs device tokens are hex strings (typically 64 hex chars = 32 bytes). */
export function isValidDeviceToken(token) {
  return typeof token === "string" && DEVICE_TOKEN_RE.test(token);
}

/** Best-effort send. Returns `{ status, reason, stale }`. */
export async function sendPush(env, deviceToken, sandbox, payload, opts = {}) {
  if (!isValidDeviceToken(deviceToken)) {
    return { status: 0, reason: "InvalidToken", stale: true };
  }
  if (!env?.APNS_KEY || !env?.APNS_KEY_ID || !env?.APNS_TEAM_ID || !env?.APNS_BUNDLE_ID) {
    return { status: 0, reason: "ApnsUnconfigured", stale: false };
  }
  const host = sandbox
    ? "https://api.sandbox.push.apple.com"
    : env.APNS_HOST || "https://api.push.apple.com";
  try {
    const jwt = await providerJwt(env);
    const headers = {
      authorization: `bearer ${jwt}`,
      "apns-topic": env.APNS_BUNDLE_ID,
      "apns-push-type": "alert",
      "apns-priority": "10",
    };
    if (typeof opts.collapseId === "string" && opts.collapseId) {
      headers["apns-collapse-id"] = opts.collapseId;
    }
    const res = await fetch(`${host}/3/device/${deviceToken}`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10_000),
    });
    let reason = "";
    if (res.status !== 200) {
      try {
        reason = (await res.json()).reason ?? "";
      } catch (_) {}
      if (res.status === 403) {
        _cachedJwt = null;
      }
      console.log(`apns push -> ${res.status} ${reason}`);
    } else {
      await res.body?.cancel?.().catch(() => {});
      console.log("apns push -> 200");
    }
    const stale =
      res.status === 410 ||
      (res.status === 400 && STALE_TOKEN_REASONS.has(reason));
    return { status: res.status, reason, stale };
  } catch (_e) {
    return { status: 0, reason: "", stale: false };
  }
}

// Test seam: drop the cached JWT.
export function _resetJwtCache() {
  _cachedJwt = null;
}
