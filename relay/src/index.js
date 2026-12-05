// diting companion relay — end-to-end-encrypted store-and-forward.
//
// The relay forwards ciphertext envelopes between a diting desktop
// producer and a paired diting-mobile consumer, and rings an APNs
// doorbell when new envelopes land. It never holds the secretbox key and
// cannot read event content. See companion-protocol (canonical in the
// diting repo) for the wire contract.

import { bearer, timingSafeEqual, tokenHash } from "./auth.js";
import { buildPushPayload, isValidDeviceToken, sendPush } from "./apns.js";

// Must track the desktop's SUPPORTED_VERSIONS (companion-protocol
// version.py): {1,2,3}. v2 added the `insight` event, v3 the non-event
// command/media message classes. A relay that lags this set 400s traffic
// the desktop legitimately emits, so the two are pinned together by test.
const SUPPORTED_VERSIONS = new Set([1, 2, 3]);
const CATEGORIES = new Set(["link", "ble", "lan", "bonjour", "env", "insight"]);

// Channel-presence window. ≥ 2× the mobile pull cadence so one missed
// poll doesn't drop a phone from the connected count.
const PRESENCE_TTL_SECONDS = 90;

// Request body byte caps (prevent oversized payloads from bloating D1).
const MAX_BODY_BYTES = 64 * 1024;
const MAX_MEDIA_BODY_BYTES = 512 * 1024;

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

async function readJsonWithLimit(request, maxBytes) {
  const clHeader = request.headers.get("content-length");
  if (clHeader !== null) {
    const declared = Number(clHeader);
    if (Number.isFinite(declared) && declared > maxBytes) {
      throw new HttpError(413, "payload too large");
    }
  }
  const buf = await request.arrayBuffer();
  if (buf.byteLength > maxBytes) {
    throw new HttpError(413, "payload too large");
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
  if (!Number.isInteger(obj.seq) || obj.seq < 1) {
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

// Trust-on-first-use: bind the channel to this bearer's hash if new,
// else require the hash to match. Returns the (existing or freshly
// created) channel row. Throws 401/403 on auth failure.
async function authorizeOrBind(env, channelId, request) {
  const token = bearer(request);
  if (!token) throw new HttpError(401, "missing bearer token");
  const hash = await tokenHash(token);
  const row = await getChannel(env, channelId);
  if (!row) {
    await env.DB.prepare(
      "INSERT INTO channels (channel, token_hash, created) VALUES (?, ?, ?)",
    )
      .bind(channelId, hash, nowSec())
      .run();
    return { channel: channelId, token_hash: hash, apns_token: null, apns_sandbox: 0 };
  }
  if (!timingSafeEqual(row.token_hash, hash)) throw new HttpError(403, "forbidden");
  return row;
}

// Read paths must not create channels: an unknown channel is a 404.
async function authorizeExisting(env, channelId, request) {
  const token = bearer(request);
  if (!token) throw new HttpError(401, "missing bearer token");
  const row = await getChannel(env, channelId);
  if (!row) throw new HttpError(404, "unknown channel");
  const hash = await tokenHash(token);
  if (!timingSafeEqual(row.token_hash, hash)) throw new HttpError(403, "forbidden");
  return row;
}

async function handleStore(env, ctx, channelId, request) {
  const body = await readJsonWithLimit(request, MAX_BODY_BYTES);
  // A cleartext push summary may ride alongside the sealed envelope as a
  // `push` sibling. Strip it before validation/storage — only the
  // encrypted envelope is ever persisted or returned to the consumer.
  const push = body && typeof body === "object" ? body.push : undefined;
  if (push !== undefined && body && typeof body === "object") delete body.push;
  const envelope = body;
  validateEnvelope(envelope, channelId);
  const row = await authorizeOrBind(env, channelId, request);

  const ttl = Number(env.TTL_SECONDS) || 604800;
  const insertRes = await env.DB.prepare(
    "INSERT INTO envelopes (channel, seq, ts, body, expiry) VALUES (?, ?, ?, ?, ?) " +
      "ON CONFLICT(channel, seq) DO NOTHING",
  )
    .bind(channelId, envelope.seq, envelope.ts, JSON.stringify(envelope), nowSec() + ttl)
    .run();

  // Ring the doorbell only when a NEW envelope landed (idempotent retries
  // insert 0 rows and must not fire duplicate notifications).
  const inserted = (insertRes?.meta?.changes ?? 0) > 0;
  if (inserted && row.apns_token) {
    const hint = (push && push.category) || request.headers.get("x-diting-category");
    const category = CATEGORIES.has(hint) ? hint : undefined;
    const detail = push && typeof push.body === "string" ? push.body : undefined;
    const payload = buildPushPayload(channelId, category, detail);
    const token = row.apns_token;
    ctx.waitUntil(
      sendPush(env, token, !!row.apns_sandbox, payload).then((res) => {
        if (res && res.stale) {
          return env.DB.prepare(
            "UPDATE channels SET apns_token = NULL WHERE channel = ? AND apns_token = ?",
          )
            .bind(channelId, token)
            .run();
        }
      }),
    );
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
  const since = Number.parseInt(url.searchParams.get("since") || "0", 10) || 0;
  const limit = Number(env.MAX_PULL) || 500;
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
  return json({
    active: (row && row.n) || 0,
    ttl_s: PRESENCE_TTL_SECONDS,
    as_of: new Date(now * 1000).toISOString(),
  });
}

async function handleRegisterApns(env, channelId, request) {
  const body = await readJsonWithLimit(request, MAX_BODY_BYTES);
  if (!body || typeof body !== "object" || !isValidDeviceToken(body.token)) {
    throw new HttpError(400, "invalid apns 'token'");
  }
  await authorizeOrBind(env, channelId, request);
  await env.DB.prepare(
    "UPDATE channels SET apns_token=?, apns_sandbox=? WHERE channel=?",
  )
    .bind(body.token, body.sandbox ? 1 : 0, channelId)
    .run();
  return json({ ok: true });
}

async function handleUnpair(env, channelId, request) {
  await authorizeExisting(env, channelId, request);
  await env.DB.prepare("DELETE FROM envelopes WHERE channel=?").bind(channelId).run();
  await env.DB.prepare("DELETE FROM commands WHERE channel=?").bind(channelId).run();
  await env.DB.prepare("DELETE FROM media WHERE channel=?").bind(channelId).run();
  await env.DB.prepare("DELETE FROM presence WHERE channel=?").bind(channelId).run();
  await env.DB.prepare("DELETE FROM channels WHERE channel=?").bind(channelId).run();
  return json({ ok: true });
}

// Store one sealed envelope onto a short-lived queue (commands or media).
// Blind like handleStore — validates envelope shape only, never reads
// `ct`. POST binds the channel TOFU so either peer can be first to it.
// - `media`: latest-frame replace semantics (drops unread older frames so
//   a viewer never falls behind or replays stale frames).
// - `commands`: purges expired rows and overwrites sequence collisions so
//   a restarted client reusing seq is never silently swallowed.
async function handleQueueStore(env, table, ttl, maxBytes, channelId, request) {
  if (!QUEUE_TABLES.has(table)) throw new HttpError(404, "not found");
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
  if (parts[0] !== "v1" || parts[1] !== "channel" || !parts[2]) {
    throw new HttpError(404, "not found");
  }
  const channelId = decodeURIComponent(parts[2]);
  const sub = parts[3];

  if (!sub) {
    if (request.method === "POST") return handleStore(env, ctx, channelId, request);
    if (request.method === "GET") return handlePull(env, channelId, url, request);
    if (request.method === "DELETE") return handleUnpair(env, channelId, request);
    throw new HttpError(405, "method not allowed");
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
  await env.DB.batch([
    env.DB.prepare("DELETE FROM envelopes WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM commands WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM media WHERE expiry<=?").bind(now),
    env.DB.prepare("DELETE FROM presence WHERE last_seen<=?").bind(presenceCutoff),
  ]);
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
