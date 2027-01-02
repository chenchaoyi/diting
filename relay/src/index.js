// diting companion relay — end-to-end-encrypted store-and-forward.
//
// The relay forwards ciphertext envelopes between a diting desktop
// producer and a paired diting-mobile consumer, and rings an APNs
// doorbell when new envelopes land. It never holds the secretbox key and
// cannot read event content. See companion-protocol (canonical in the
// diting repo) for the wire contract.

import { bearer, timingSafeEqual, tokenHash } from "./auth.js";
import { buildPushPayload, isValidDeviceToken, sendPush } from "./apns.js";
import { ChannelHub } from "./channel_hub.js";

export { ChannelHub };

// Must track the desktop's SUPPORTED_VERSIONS (companion-protocol
// version.py): {1,2,3,4}. v2 added the `insight` event, v3 the non-event
// command/media message classes, v4 silent desktop telemetry & controls.
// A relay that lags this set 400s traffic the desktop legitimately emits,
// so the two are pinned together by test.
const SUPPORTED_VERSIONS = new Set([1, 2, 3, 4]);
const CATEGORIES = new Set(["link", "ble", "lan", "bonjour", "env", "insight"]);

// Channel-presence window. ≥ 2× the mobile pull cadence so one missed
// poll doesn't drop a phone from the connected count.
const PRESENCE_TTL_SECONDS = 90;

// Request body byte caps (prevent oversized payloads from bloating D1).
const MAX_BODY_BYTES = 64 * 1024;
const MAX_MEDIA_BODY_BYTES = 512 * 1024;
const MAX_CHANNEL_ID_LENGTH = 128;
const MAX_PUSH_DEVICES_PER_CHANNEL = 16;

// Remote-camera control/media plane: short-lived, delete-on-delivery
// queues, deliberately off the 7-day `envelopes` store. Media uses
// latest-frame replace semantics with a short TTL matching desktop
// liveness so reopening the viewer never replays stale frames.
const COMMAND_TTL_SECONDS = 120;
const MEDIA_TTL_SECONDS = 30;
const MAX_MEDIA_PULL = 1;
const MAX_COMMAND_PULL = 64;

// Only these queue tables may be named in a drain/store SQL statement.
const QUEUE_TABLES = new Set(["commands", "media"]);

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json" },
  });

const nowSec = () => Math.floor(Date.now() / 1000);

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function isNoSuchTableError(err) {
  return String(err?.message || err).toLowerCase().includes("no such table");
}

function isMissingColumnError(err) {
  return String(err?.message || err).toLowerCase().includes("no such column");
}

function sanitizePushPrefs(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const out = {};
  if (typeof raw.enabled === "boolean") out.enabled = raw.enabled;
  if (typeof raw.critical_only === "boolean") out.critical_only = raw.critical_only;
  if (typeof raw.allow_critical === "boolean") out.allow_critical = raw.allow_critical;
  if (Array.isArray(raw.categories)) {
    out.categories = raw.categories.filter((c) => typeof c === "string" && CATEGORIES.has(c));
  }
  if (Number.isInteger(raw.cooldown_s) && raw.cooldown_s >= 0 && raw.cooldown_s <= 86400) {
    out.cooldown_s = raw.cooldown_s;
  }
  if (raw.paused_until === null) {
    out.paused_until = null;
  } else if (Number.isInteger(raw.paused_until) && raw.paused_until > 0) {
    out.paused_until = raw.paused_until;
  }
  if (
    Number.isInteger(raw.quiet_start_min) &&
    raw.quiet_start_min >= 0 &&
    raw.quiet_start_min <= 1439 &&
    Number.isInteger(raw.quiet_end_min) &&
    raw.quiet_end_min >= 0 &&
    raw.quiet_end_min <= 1439 &&
    raw.quiet_start_min !== raw.quiet_end_min
  ) {
    out.quiet_start_min = raw.quiet_start_min;
    out.quiet_end_min = raw.quiet_end_min;
    out.tz_offset_min =
      Number.isInteger(raw.tz_offset_min) && raw.tz_offset_min >= -840 && raw.tz_offset_min <= 840
        ? raw.tz_offset_min
        : 0;
  }
  return out;
}

function shouldDeliverDevicePush(dev, { category, critical, now }) {
  const prefs = dev.prefs || {};
  if (prefs.enabled === false) return false;
  if (Number.isInteger(prefs.paused_until) && prefs.paused_until > now) return false;
  if (critical) {
    return prefs.allow_critical !== false;
  }
  if (prefs.critical_only === true) return false;
  if (Array.isArray(prefs.categories)) {
    const effCat = category || "insight";
    if (!prefs.categories.includes(effCat)) return false;
  }
  if (
    Number.isInteger(prefs.quiet_start_min) &&
    Number.isInteger(prefs.quiet_end_min)
  ) {
    const tzOff = Number.isInteger(prefs.tz_offset_min) ? prefs.tz_offset_min : 0;
    const localMin = (((Math.floor(now / 60) + tzOff) % 1440) + 1440) % 1440;
    const st = prefs.quiet_start_min;
    const en = prefs.quiet_end_min;
    const inQuiet = st < en ? localMin >= st && localMin < en : localMin >= st || localMin < en;
    if (inQuiet) return false;
  }
  const cd = Number.isInteger(prefs.cooldown_s) ? prefs.cooldown_s : 0;
  const lastAt = Number.isInteger(dev.lastPushAt) ? dev.lastPushAt : 0;
  if (cd > 0 && lastAt > 0 && now - lastAt < cd) return false;
  return true;
}

async function readJsonWithLimit(request, maxBytes) {
  const clHeader = request.headers.get("content-length");
  if (clHeader !== null) {
    const declared = Number(clHeader);
    if (Number.isFinite(declared) && declared > maxBytes) {
      throw new HttpError(413, "payload too large");
    }
  }
  let buf;
  if (request.body && typeof request.body.getReader === "function") {
    const reader = request.body.getReader();
    const chunks = [];
    let total = 0;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (!value || value.byteLength === 0) continue;
        total += value.byteLength;
        if (total > maxBytes) {
          await reader.cancel().catch(() => {});
          throw new HttpError(413, "payload too large");
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    const merged = new Uint8Array(total);
    let offset = 0;
    for (const c of chunks) {
      merged.set(c, offset);
      offset += c.byteLength;
    }
    buf = merged;
  } else {
    const ab = await request.arrayBuffer();
    if (ab.byteLength > maxBytes) {
      throw new HttpError(413, "payload too large");
    }
    buf = new Uint8Array(ab);
  }
  try {
    return JSON.parse(new TextDecoder().decode(buf));
  } catch {
    throw new HttpError(400, "body is not JSON");
  }
}

function validateEnvelope(obj, channelId) {
  if (typeof obj !== "object" || obj === null || Array.isArray(obj)) {
    throw new HttpError(400, "envelope must be an object");
  }
  for (const k of ["v", "ch", "seq", "ts", "n", "ct"]) {
    if (!(k in obj)) throw new HttpError(400, `envelope missing '${k}'`);
  }
  if (!SUPPORTED_VERSIONS.has(obj.v)) {
    throw new HttpError(400, `unsupported protocol version: ${obj.v}`);
  }
  if (obj.ch !== channelId) throw new HttpError(400, "envelope 'ch' != path");
  if (!Number.isSafeInteger(obj.seq) || obj.seq < 1) {
    throw new HttpError(400, "envelope 'seq' must be an integer >= 1");
  }
  for (const k of ["ts", "n", "ct"]) {
    if (typeof obj[k] !== "string" || !obj[k]) {
      throw new HttpError(400, `envelope '${k}' must be a non-empty string`);
    }
  }
}

// Opaque, per-channel, non-reversible dedupe key for a pulling phone.
// All phones on a channel share the bearer token, so the token can't
// separate them — but the Worker has the connection IP. We hash it with
// the channel as salt and NEVER store the IP. Phones behind one NAT
// collapse to a single entry (undercount); we never store identity.
// When the IP is absent (local/test), a fixed sentinel makes any pull
// register as one puller.
async function pullerKey(channelId, request) {
  const ip = request.headers.get("cf-connecting-ip") || "local";
  const data = new TextEncoder().encode(`${channelId}:${ip}`);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

async function getChannel(env, channelId) {
  return env.DB.prepare(
    "SELECT channel, token_hash, apns_token, apns_sandbox FROM channels WHERE channel=?",
  )
    .bind(channelId)
    .first();
}

async function isChannelRevoked(env, channelId) {
  try {
    const revoked = await env.DB.prepare(
      "SELECT channel FROM revoked_channels WHERE channel=?",
    )
      .bind(channelId)
      .first();
    return Boolean(revoked);
  } catch (e) {
    if (isNoSuchTableError(e)) return false;
    throw e;
  }
}

// Trust-on-first-use: bind the channel to this bearer's hash if new,
// else require the hash to match. Uses a single atomic INSERT ... WHERE NOT
// EXISTS against `revoked_channels` so a concurrent unpair can never be
// resurrected by a late writer.
async function authorizeOrBind(env, channelId, request) {
  const token = bearer(request);
  if (!token) throw new HttpError(401, "missing bearer token");
  const hash = await tokenHash(token);
  try {
    await env.DB.prepare(
      "INSERT INTO channels (channel, token_hash, created) " +
        "SELECT ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM revoked_channels WHERE channel = ?) " +
        "ON CONFLICT(channel) DO NOTHING",
    )
      .bind(channelId, hash, nowSec(), channelId)
      .run();
  } catch (e) {
    if (!isNoSuchTableError(e)) throw e;
    await env.DB.prepare(
      "INSERT INTO channels (channel, token_hash, created) VALUES (?, ?, ?) ON CONFLICT(channel) DO NOTHING",
    )
      .bind(channelId, hash, nowSec())
      .run();
  }
  if (await isChannelRevoked(env, channelId)) {
    throw new HttpError(403, "channel revoked");
  }
  const row = await getChannel(env, channelId);
  if (!row || !timingSafeEqual(row.token_hash, hash)) {
    throw new HttpError(403, "forbidden");
  }
  return row;
}

// Read paths must not create channels: an unknown channel is a 404,
// while an explicitly unpaired channel tombstoned in `revoked_channels`
// returns 403 even if a stale channel row existed.
async function authorizeExisting(env, channelId, request) {
  const token = bearer(request);
  if (!token) throw new HttpError(401, "missing bearer token");
  if (await isChannelRevoked(env, channelId)) {
    throw new HttpError(403, "channel revoked");
  }
  const row = await getChannel(env, channelId);
  if (!row) {
    throw new HttpError(404, "unknown channel");
  }
  const hash = await tokenHash(token);
  if (!timingSafeEqual(row.token_hash, hash)) throw new HttpError(403, "forbidden");
  return row;
}

function getChannelHub(env, channelId) {
  if (!env.CHANNEL_HUB) return null;
  const id = env.CHANNEL_HUB.idFromName(channelId);
  return env.CHANNEL_HUB.get(id);
}

async function listPushDevices(env, channelId, legacyRow) {
  try {
    const { results } = await env.DB.prepare(
      "SELECT token, sandbox, prefs_json, last_push_at FROM push_devices WHERE channel=? ORDER BY updated DESC LIMIT ?",
    )
      .bind(channelId, MAX_PUSH_DEVICES_PER_CHANNEL)
      .all();
    if (results && results.length > 0) {
      return results.map((r) => {
        let prefs = {};
        if (typeof r.prefs_json === "string" && r.prefs_json) {
          try {
            prefs = sanitizePushPrefs(JSON.parse(r.prefs_json));
          } catch {}
        }
        return {
          token: r.token,
          sandbox: !!r.sandbox,
          prefs,
          lastPushAt: Number(r.last_push_at) || 0,
        };
      });
    }
  } catch (e) {
    if (isMissingColumnError(e)) {
      const { results } = await env.DB.prepare(
        "SELECT token, sandbox FROM push_devices WHERE channel=? ORDER BY updated DESC LIMIT ?",
      )
        .bind(channelId, MAX_PUSH_DEVICES_PER_CHANNEL)
        .all();
      if (results && results.length > 0) {
        return results.map((r) => ({ token: r.token, sandbox: !!r.sandbox, prefs: {}, lastPushAt: 0 }));
      }
    } else if (!isNoSuchTableError(e)) {
      throw e;
    }
  }
  if (legacyRow && legacyRow.apns_token) {
    return [{ token: legacyRow.apns_token, sandbox: !!legacyRow.apns_sandbox, prefs: {}, lastPushAt: 0 }];
  }
  return [];
}

async function pruneStalePushToken(env, channelId, token) {
  const norm = typeof token === "string" ? token.toLowerCase() : token;
  try {
    await env.DB.prepare("DELETE FROM push_devices WHERE channel=? AND LOWER(token)=?")
      .bind(channelId, norm)
      .run();
  } catch (e) {
    if (!isNoSuchTableError(e)) throw e;
  }
  await env.DB.prepare(
    "UPDATE channels SET apns_token = NULL WHERE channel = ? AND LOWER(apns_token) = ?",
  )
    .bind(channelId, norm)
    .run();
}

async function handleStore(env, ctx, channelId, request) {
  if (!bearer(request)) throw new HttpError(401, "missing bearer token");
  const body = await readJsonWithLimit(request, MAX_BODY_BYTES);
  // A cleartext push summary may ride alongside the sealed envelope as a
  // `push` sibling. Strip it before validation/storage — only the
  // encrypted envelope is ever persisted or returned to the consumer.
  const push = body && typeof body === "object" ? body.push : undefined;
  if (push !== undefined && body && typeof body === "object") delete body.push;
  const envelope = body;
  validateEnvelope(envelope, channelId);
  const row = await authorizeOrBind(env, channelId, request);

  const now = nowSec();
  const ttl = Number(env.TTL_SECONDS) || 604800;
  const insertRes = await env.DB.prepare(
    "INSERT INTO envelopes (channel, seq, ts, body, expiry) VALUES (?, ?, ?, ?, ?) " +
      "ON CONFLICT(channel, seq) DO UPDATE SET ts=excluded.ts, body=excluded.body, expiry=excluded.expiry " +
      "WHERE envelopes.expiry<=?",
  )
    .bind(channelId, envelope.seq, envelope.ts, JSON.stringify(envelope), now + ttl, now)
    .run();

  // Ring the doorbell + fan out over live WebSockets only when a NEW envelope
  // landed (idempotent retries insert 0 rows and must not fire duplicates).
  const inserted = (insertRes?.meta?.changes ?? 0) > 0;
  if (inserted) {
    const hub = getChannelHub(env, channelId);
    if (hub) {
      ctx.waitUntil(hub.broadcast("event", envelope, "mobile").catch(() => 0));
    }
    const silent =
      request.headers.get("x-diting-silent") === "1" || Boolean(push && push.silent);
    const hint = (push && push.category) || request.headers.get("x-diting-category");
    const category = CATEGORIES.has(hint) ? hint : undefined;
    const detail = push && typeof push.body === "string" ? push.body : undefined;
    const isCritical = Boolean(push && push.critical);
    const allDevices = silent ? [] : await listPushDevices(env, channelId, row);
    const devices = allDevices.filter((dev) =>
      shouldDeliverDevicePush(dev, { category, critical: isCritical, now }),
    );
    if (devices.length > 0) {
      const payload = buildPushPayload(channelId, category, detail, {
        seq: envelope.seq,
        critical: isCritical,
      });
      // Scope collapse IDs by channel prefix so multi-Mac notifications never
      // overwrite each other, and collapse non-critical insights while keeping
      // critical security alerts distinct on the lock screen.
      const chanPrefix = channelId.slice(0, 12);
      const collapseId = isCritical
        ? undefined
        : `diting-${chanPrefix}-${category || "activity"}`;
      ctx.waitUntil(
        Promise.allSettled(
          devices.map((dev) =>
            sendPush(env, dev.token, dev.sandbox, payload, { collapseId }).then(async (res) => {
              if (res && res.stale) {
                return pruneStalePushToken(env, channelId, dev.token);
              }
              if (!isCritical) {
                try {
                  await env.DB.prepare(
                    "UPDATE push_devices SET last_push_at=? WHERE channel=? AND token=?",
                  )
                    .bind(now, channelId, dev.token)
                    .run();
                } catch {}
              }
            }),
          ),
        ),
      );
    }
  }
  return json({ ok: true, seq: envelope.seq });
}

async function handlePull(env, channelId, url, request) {
  await authorizeExisting(env, channelId, request);
  // The phone's authenticated pull is the presence heartbeat: upsert an
  // opaque per-connection key so the desktop can show a connected count.
  // Only /pull registers presence — /presence (the desktop poll) never
  // does, so the desktop reading the count cannot inflate it.
  const puller = await pullerKey(channelId, request);
  await env.DB.prepare(
    "INSERT INTO presence (channel, puller, last_seen) VALUES (?, ?, ?) " +
      "ON CONFLICT(channel, puller) DO UPDATE SET last_seen=excluded.last_seen",
  )
    .bind(channelId, puller, nowSec())
    .run();
  const rawSince = Number.parseInt(url.searchParams.get("since") || "0", 10);
  const since = Number.isSafeInteger(rawSince) && rawSince > 0 ? rawSince : 0;
  const maxPull = Number(env.MAX_PULL) || 500;
  const requestedLimit = Number.parseInt(url.searchParams.get("limit") || "", 10);
  const limit =
    Number.isSafeInteger(requestedLimit) && requestedLimit > 0
      ? Math.min(requestedLimit, maxPull)
      : maxPull;
  const now = nowSec();
  // Lazy purge expired rows for this channel, then read live ones.
  await env.DB.prepare("DELETE FROM envelopes WHERE channel=? AND expiry<=?")
    .bind(channelId, now)
    .run();
  const { results } = await env.DB.prepare(
    "SELECT seq, body FROM envelopes WHERE channel=? AND seq>? AND expiry>? " +
      "ORDER BY seq ASC LIMIT ?",
  )
    .bind(channelId, since, now, limit)
    .all();
  const envelopes = results.map((r) => JSON.parse(r.body));
  const cursor = envelopes.length ? envelopes[envelopes.length - 1].seq : since;
  return json({ envelopes, cursor });
}

// Count-only channel presence. Read-only: does NOT register the caller
// as a puller (only /pull does), so a desktop polling this never inflates
// the count. Lazy-prunes expired rows, then counts the live ones. Returns
// no device identity — just a number, the window width, and a timestamp.
async function handlePresence(env, channelId, request) {
  await authorizeExisting(env, channelId, request);
  const now = nowSec();
  const cutoff = now - PRESENCE_TTL_SECONDS;
  await env.DB.prepare("DELETE FROM presence WHERE channel=? AND last_seen<=?")
    .bind(channelId, cutoff)
    .run();
  const row = await env.DB.prepare(
    "SELECT COUNT(*) AS n FROM presence WHERE channel=? AND last_seen>?",
  )
    .bind(channelId, cutoff)
    .first();
  let wsActive = 0;
  const hub = getChannelHub(env, channelId);
  if (hub) {
    try {
      wsActive = (await hub.activeCount("mobile")) || 0;
    } catch {}
  }
  const pollActive = (row && row.n) || 0;
  return json({
    active: Math.max(pollActive, wsActive),
    ws_active: wsActive,
    ttl_s: PRESENCE_TTL_SECONDS,
    as_of: new Date(now * 1000).toISOString(),
  });
}

async function handleRegisterApns(env, channelId, request) {
  if (!bearer(request)) throw new HttpError(401, "missing bearer token");
  const body = await readJsonWithLimit(request, MAX_BODY_BYTES);
  if (!body || typeof body !== "object" || !isValidDeviceToken(body.token)) {
    throw new HttpError(400, "invalid apns 'token'");
  }
  await authorizeOrBind(env, channelId, request);
  const token = body.token.toLowerCase();
  const sandbox = body.sandbox ? 1 : 0;
  const hasPrefs = body.prefs !== undefined;
  const prefsJson = JSON.stringify(sanitizePushPrefs(body.prefs));
  const now = nowSec();
  try {
    const upsertStmt = hasPrefs
      ? env.DB.prepare(
          "INSERT INTO push_devices (channel, token, sandbox, updated, prefs_json) VALUES (?, ?, ?, ?, ?) " +
            "ON CONFLICT(channel, token) DO UPDATE SET sandbox=excluded.sandbox, updated=excluded.updated, prefs_json=excluded.prefs_json",
        ).bind(channelId, token, sandbox, now, prefsJson)
      : env.DB.prepare(
          "INSERT INTO push_devices (channel, token, sandbox, updated) VALUES (?, ?, ?, ?) " +
            "ON CONFLICT(channel, token) DO UPDATE SET sandbox=excluded.sandbox, updated=excluded.updated",
        ).bind(channelId, token, sandbox, now);
    await env.DB.batch([
      env.DB.prepare(
        "UPDATE channels SET apns_token=?, apns_sandbox=? WHERE channel=?",
      ).bind(token, sandbox, channelId),
      upsertStmt,
      env.DB.prepare(
        "DELETE FROM push_devices WHERE channel=? AND token NOT IN (" +
          "SELECT token FROM push_devices WHERE channel=? ORDER BY updated DESC, token DESC LIMIT ?" +
          ")",
      ).bind(channelId, channelId, MAX_PUSH_DEVICES_PER_CHANNEL),
    ]);
  } catch (e) {
    if (isMissingColumnError(e)) {
      await env.DB.batch([
        env.DB.prepare(
          "UPDATE channels SET apns_token=?, apns_sandbox=? WHERE channel=?",
        ).bind(token, sandbox, channelId),
        env.DB.prepare(
          "INSERT INTO push_devices (channel, token, sandbox, updated) VALUES (?, ?, ?, ?) " +
            "ON CONFLICT(channel, token) DO UPDATE SET sandbox=excluded.sandbox, updated=excluded.updated",
        ).bind(channelId, token, sandbox, now),
      ]);
    } else if (!isNoSuchTableError(e)) {
      throw e;
    } else {
      await env.DB.prepare(
        "UPDATE channels SET apns_token=?, apns_sandbox=? WHERE channel=?",
      )
        .bind(token, sandbox, channelId)
        .run();
    }
  }
  return json({ ok: true });
}

async function handleUnpair(env, _ctx, channelId, request) {
  await authorizeExisting(env, channelId, request);
  const now = nowSec();
  const coreDeletes = [
    env.DB.prepare("DELETE FROM envelopes WHERE channel=?").bind(channelId),
    env.DB.prepare("DELETE FROM commands WHERE channel=?").bind(channelId),
    env.DB.prepare("DELETE FROM media WHERE channel=?").bind(channelId),
    env.DB.prepare("DELETE FROM presence WHERE channel=?").bind(channelId),
    env.DB.prepare("DELETE FROM channels WHERE channel=?").bind(channelId),
  ];
  try {
    await env.DB.batch([
      env.DB.prepare(
        "INSERT INTO revoked_channels (channel, revoked_at) VALUES (?, ?) " +
          "ON CONFLICT(channel) DO UPDATE SET revoked_at=excluded.revoked_at",
      ).bind(channelId, now),
      env.DB.prepare("DELETE FROM push_devices WHERE channel=?").bind(channelId),
      ...coreDeletes,
    ]);
  } catch (e) {
    if (!isNoSuchTableError(e)) throw e;
    await env.DB.batch(coreDeletes);
  }
  const hub = getChannelHub(env, channelId);
  if (hub) {
    await hub.closeAll("channel unpaired").catch(() => 0);
  }
  return json({ ok: true });
}

async function handleWebSocket(env, channelId, request) {
  if (request.headers.get("upgrade")?.toLowerCase() !== "websocket") {
    throw new HttpError(426, "expected websocket upgrade");
  }
  await authorizeOrBind(env, channelId, request);
  const hub = getChannelHub(env, channelId);
  if (!hub) {
    throw new HttpError(503, "realtime hub unavailable");
  }
  return hub.fetch(request);
}

// Store one sealed envelope onto a short-lived queue (commands or media).
// Blind like handleStore — validates envelope shape only, never reads
// `ct`. POST binds the channel TOFU so either peer can be first to it.
// - `media`: latest-frame replace semantics (drops unread older frames so
//   a viewer never falls behind or replays stale frames).
// - `commands`: purges expired rows and overwrites sequence collisions so
//   a restarted client reusing seq is never silently swallowed.
async function handleQueueStore(env, ctx, table, ttl, maxBytes, channelId, request) {
  if (!QUEUE_TABLES.has(table)) throw new HttpError(404, "not found");
  if (!bearer(request)) throw new HttpError(401, "missing bearer token");
  const envelope = await readJsonWithLimit(request, maxBytes);
  validateEnvelope(envelope, channelId);
  await authorizeOrBind(env, channelId, request);
  const now = nowSec();
  const expiry = now + ttl;
  const raw = JSON.stringify(envelope);
  if (table === "media") {
    await env.DB.batch([
      env.DB.prepare("DELETE FROM media WHERE channel=?").bind(channelId),
      env.DB.prepare(
        "INSERT INTO media (channel, seq, ts, body, expiry) VALUES (?, ?, ?, ?, ?)",
      ).bind(channelId, envelope.seq, envelope.ts, raw, expiry),
    ]);
  } else {
    await env.DB.batch([
      env.DB.prepare("DELETE FROM commands WHERE channel=? AND expiry<=?").bind(
        channelId,
        now,
      ),
      env.DB.prepare(
        "INSERT INTO commands (channel, seq, ts, body, expiry) VALUES (?, ?, ?, ?, ?) " +
          "ON CONFLICT(channel, seq) DO UPDATE SET ts=excluded.ts, body=excluded.body, expiry=excluded.expiry",
      ).bind(channelId, envelope.seq, envelope.ts, raw, expiry),
    ]);
  }
  const hub = getChannelHub(env, channelId);
  if (hub) {
    const kind = table === "media" ? "media" : "command";
    const targetRole = table === "media" ? "mobile" : "desktop";
    ctx.waitUntil(hub.broadcast(kind, envelope, targetRole).catch(() => 0));
  }
  return json({ ok: true, seq: envelope.seq });
}

// Drain the live head of a queue in sequence order, up to `cap`, and
// DELETE atomically in one SQL statement (delete-on-delivery). Rows are
// served at most once even under concurrent polls.
async function handleQueueDrain(env, table, cap, channelId, request) {
  if (!QUEUE_TABLES.has(table)) throw new HttpError(404, "not found");
  await authorizeExisting(env, channelId, request);
  const now = nowSec();
  await env.DB.prepare(`DELETE FROM ${table} WHERE channel=? AND expiry<=?`)
    .bind(channelId, now)
    .run();
  const { results } = await env.DB.prepare(
    `DELETE FROM ${table} WHERE rowid IN (` +
      `SELECT rowid FROM ${table} WHERE channel=? AND expiry>? ORDER BY seq ASC LIMIT ?` +
      `) RETURNING seq, body`,
  )
    .bind(channelId, now, cap)
    .all();
  results.sort((a, b) => a.seq - b.seq);
  const envelopes = results.map((r) => JSON.parse(r.body));
  return json({ envelopes });
}

async function route(request, env, ctx) {
  const url = new URL(request.url);
  const parts = url.pathname.split("/").filter(Boolean); // ["v1","channel",":id",...]
  if (parts.length === 0) return new Response("diting companion relay\n");
  if (parts.length === 1 && parts[0] === "healthz" && request.method === "GET") {
    return json({ ok: true, service: "diting-companion-relay" }, 200);
  }
  if (parts.length > 4 || parts[0] !== "v1" || parts[1] !== "channel" || !parts[2]) {
    throw new HttpError(404, "not found");
  }
  let channelId;
  try {
    channelId = decodeURIComponent(parts[2]);
  } catch {
    throw new HttpError(400, "invalid channel id");
  }
  if (!channelId || channelId.length > MAX_CHANNEL_ID_LENGTH) {
    throw new HttpError(400, "invalid channel id");
  }
  const sub = parts[3];

  if (!sub) {
    if (request.method === "POST") return handleStore(env, ctx, channelId, request);
    if (request.method === "GET") return handlePull(env, channelId, url, request);
    if (request.method === "DELETE") return handleUnpair(env, ctx, channelId, request);
    throw new HttpError(405, "method not allowed");
  }
  if (sub === "ws" && request.method === "GET") {
    return handleWebSocket(env, channelId, request);
  }
  if (sub === "apns" && request.method === "POST") {
    return handleRegisterApns(env, channelId, request);
  }
  if (sub === "presence" && request.method === "GET") {
    return handlePresence(env, channelId, request);
  }
  // Remote-camera control/media plane. By convention the phone POSTs
  // commands + GETs media, the desktop GETs commands + POSTs media; the
  // relay does not (and with one shared token cannot) enforce direction.
  if (sub === "command") {
    if (request.method === "POST") {
      return handleQueueStore(
        env,
        ctx,
        "commands",
        COMMAND_TTL_SECONDS,
        MAX_BODY_BYTES,
        channelId,
        request,
      );
    }
    if (request.method === "GET") {
      return handleQueueDrain(env, "commands", MAX_COMMAND_PULL, channelId, request);
    }
    throw new HttpError(405, "method not allowed");
  }
  if (sub === "media") {
    if (request.method === "POST") {
      return handleQueueStore(
        env,
        ctx,
        "media",
        MEDIA_TTL_SECONDS,
        MAX_MEDIA_BODY_BYTES,
        channelId,
        request,
      );
    }
    if (request.method === "GET") {
      return handleQueueDrain(env, "media", MAX_MEDIA_PULL, channelId, request);
    }
    throw new HttpError(405, "method not allowed");
  }
  throw new HttpError(404, "not found");
}

async function pruneExpired(env) {
  const now = nowSec();
  const presenceCutoff = now - PRESENCE_TTL_SECONDS;
  const revokedCutoff = now - 30 * 86400;
  const pushDeviceCutoff = now - 90 * 86400;
  await env.DB.batch([
    env.DB.prepare("DELETE FROM envelopes WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM commands WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM media WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM presence WHERE last_seen<=?").bind(presenceCutoff),
  ]);
  try {
    await env.DB.prepare("DELETE FROM revoked_channels WHERE revoked_at<=?")
      .bind(revokedCutoff)
      .run();
  } catch {}
  try {
    await env.DB.prepare("DELETE FROM push_devices WHERE updated<=?")
      .bind(pushDeviceCutoff)
      .run();
    // Clear legacy channels.apns_token whenever its backing push_devices row
    // has aged out, so expired 90-day tokens cannot resurrect via fallback.
    await env.DB.prepare(
      "UPDATE channels SET apns_token = NULL " +
        "WHERE apns_token IS NOT NULL AND NOT EXISTS (" +
        "SELECT 1 FROM push_devices " +
        "WHERE push_devices.channel = channels.channel " +
        "AND push_devices.token = channels.apns_token)",
    ).run();
    // Prune abandoned channels older than 90 days that have zero active rows
    // across envelopes, commands, media, presence, or push_devices.
    await env.DB.prepare(
      "DELETE FROM channels " +
        "WHERE created <= ? " +
        "AND apns_token IS NULL " +
        "AND NOT EXISTS (SELECT 1 FROM envelopes WHERE envelopes.channel = channels.channel) " +
        "AND NOT EXISTS (SELECT 1 FROM commands WHERE commands.channel = channels.channel) " +
        "AND NOT EXISTS (SELECT 1 FROM media WHERE media.channel = channels.channel) " +
        "AND NOT EXISTS (SELECT 1 FROM presence WHERE presence.channel = channels.channel) " +
        "AND NOT EXISTS (SELECT 1 FROM push_devices WHERE push_devices.channel = channels.channel)",
    )
      .bind(pushDeviceCutoff)
      .run();
  } catch {}
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await route(request, env, ctx);
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.message }, e.status);
      return json({ error: "internal error" }, 500);
    }
  },
  async scheduled(_controller, env, _ctx) {
    await pruneExpired(env);
  },
};
