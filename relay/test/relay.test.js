// Relay integration tests — run inside the Workers runtime with a local
// D1 (`npm ci && npm test`). NOTE: authored without a reachable npm
// registry, so these were not executed in-repo; treat a first run as
// part of relay bring-up.

import { env, createExecutionContext, waitOnExecutionContext } from "cloudflare:test";
import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index.js";
import { tokenHash } from "../src/auth.js";
import mig0001 from "../migrations/0001_init.sql?raw";
import mig0002 from "../migrations/0002_presence.sql?raw";
import mig0003 from "../migrations/0003_command_media.sql?raw";
import mig0004 from "../migrations/0004_push_devices.sql?raw";
import mig0005 from "../migrations/0005_revoked_channels.sql?raw";
import mig0006 from "../migrations/0006_prune_indexes.sql?raw";
import mig0007 from "../migrations/0007_push_prefs.sql?raw";

const CH = "chan-1";
const TOKEN = "test-bearer-token";
const AUTH = { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" };
const VALID_APNS_TOKEN = "a".repeat(64);

function splitSqlStatements(sqlText) {
  const withoutLineComments = sqlText
    .split("\n")
    .map((line) => line.replace(/--.*$/, ""))
    .join("\n");
  return withoutLineComments
    .split(";")
    .map((stmt) => stmt.trim())
    .filter(Boolean);
}

const DROP_TABLES = [
  "DROP TABLE IF EXISTS envelopes",
  "DROP TABLE IF EXISTS channels",
  "DROP TABLE IF EXISTS presence",
  "DROP TABLE IF EXISTS commands",
  "DROP TABLE IF EXISTS media",
  "DROP TABLE IF EXISTS push_devices",
  "DROP TABLE IF EXISTS revoked_channels",
];

const MIGRATION_STATEMENTS = [
  mig0001,
  mig0002,
  mig0003,
  mig0004,
  mig0005,
  mig0006,
  mig0007,
].flatMap(splitSqlStatements);

beforeEach(async () => {
  for (const stmt of DROP_TABLES) await env.DB.prepare(stmt).run();
  for (const stmt of MIGRATION_STATEMENTS) await env.DB.prepare(stmt).run();
});

function envelope(seq) {
  return { v: 1, ch: CH, seq, ts: "2026-05-20T12:00:00+08:00", n: "bm9uY2U", ct: "Y2lwaGVy" };
}

async function call(method, path, { body, headers } = {}) {
  const ctx = createExecutionContext();
  const req = new Request(`https://relay.test${path}`, {
    method,
    headers: headers || {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const res = await worker.fetch(req, env, ctx);
  await waitOnExecutionContext(ctx);
  return res;
}

const store = (seq) => call("POST", `/v1/channel/${CH}`, { body: envelope(seq), headers: AUTH });
const pull = (since) =>
  call("GET", `/v1/channel/${CH}${since != null ? `?since=${since}` : ""}`, { headers: AUTH });
// A pull from a specific source IP — the relay keys presence on the
// connection, so different IPs are distinct pullers, repeats are one.
const pullFrom = (ip) =>
  call("GET", `/v1/channel/${CH}`, { headers: { ...AUTH, "cf-connecting-ip": ip } });
const presence = (headers) =>
  call("GET", `/v1/channel/${CH}/presence`, { headers: headers || AUTH });

describe("store and forward", () => {
  it("stores then forwards in order", async () => {
    expect((await store(1)).status).toBe(200);
    expect((await store(2)).status).toBe(200);
    const res = await pull(0);
    expect(res.status).toBe(200);
    const { envelopes, cursor } = await res.json();
    expect(envelopes.map((e) => e.seq)).toEqual([1, 2]);
    expect(cursor).toBe(2);
  });

  it("pulls only items after the cursor", async () => {
    await store(1);
    await store(2);
    await store(3);
    const { envelopes, cursor } = await (await pull(1)).json();
    expect(envelopes.map((e) => e.seq)).toEqual([2, 3]);
    expect(cursor).toBe(3);
  });

  it("strips the cleartext push sibling before storing the envelope", async () => {
    const res = await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(1), push: { body: "BLE nearby: 客厅电视", category: "ble" } },
      headers: AUTH,
    });
    expect(res.status).toBe(200);
    const { envelopes } = await (await pull(0)).json();
    expect(envelopes).toHaveLength(1);
    expect(envelopes[0]).toEqual(envelope(1)); // push not persisted
    expect(envelopes[0].push).toBeUndefined();
  });

  it("is idempotent for a retried seq", async () => {
    await store(1);
    await store(1);
    const { envelopes } = await (await pull(0)).json();
    expect(envelopes.map((e) => e.seq)).toEqual([1]);
  });

  it("excludes expired envelopes", async () => {
    await store(1); // binds the channel via TOFU
    await env.DB.prepare(
      "INSERT INTO envelopes (channel, seq, ts, body, expiry) VALUES (?, ?, ?, ?, ?)",
    )
      .bind(CH, 2, "2026-05-20T12:00:02+08:00", JSON.stringify(envelope(2)), 1)
      .run();
    const { envelopes } = await (await pull(0)).json();
    expect(envelopes.map((e) => e.seq)).toEqual([1]); // seq 2 expired
  });
});

describe("auth", () => {
  it("rejects a wrong bearer with 403", async () => {
    await store(1); // binds channel to TOKEN's hash
    const res = await call("GET", `/v1/channel/${CH}`, {
      headers: { authorization: "Bearer wrong-token" },
    });
    expect(res.status).toBe(403);
  });

  it("rejects a missing bearer with 401", async () => {
    const res = await call("POST", `/v1/channel/${CH}`, { body: envelope(1) });
    expect(res.status).toBe(401);
  });

  it("404s a pull on an unknown channel", async () => {
    const res = await call("GET", `/v1/channel/never-paired`, { headers: AUTH });
    expect(res.status).toBe(404);
  });

  it("binds token_hash on first contact (TOFU)", async () => {
    await store(1);
    const row = await env.DB.prepare("SELECT token_hash FROM channels WHERE channel=?")
      .bind(CH)
      .first();
    expect(row.token_hash).toBe(await tokenHash(TOKEN));
  });
});

describe("validation", () => {
  it("rejects an unsupported version", async () => {
    const res = await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(1), v: 5 },
      headers: AUTH,
    });
    expect(res.status).toBe(400);
  });

  it("accepts v2, v3, and v4 (tracks the desktop's supported set)", async () => {
    expect((await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(1), v: 2 }, headers: AUTH,
    })).status).toBe(200);
    expect((await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(2), v: 3 }, headers: AUTH,
    })).status).toBe(200);
    expect((await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(3), v: 4 }, headers: AUTH,
    })).status).toBe(200);
  });

  it("rejects a bad seq", async () => {
    const res = await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(0) },
      headers: AUTH,
    });
    expect(res.status).toBe(400);
  });

  it("rejects a channel/path mismatch", async () => {
    const res = await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(1), ch: "other" },
      headers: AUTH,
    });
    expect(res.status).toBe(400);
  });
});

describe("apns registration + unpair", () => {
  it("stores a valid hex apns token", async () => {
    expect(
      (await call("POST", `/v1/channel/${CH}/apns`, {
        body: { token: VALID_APNS_TOKEN, sandbox: true },
        headers: AUTH,
      })).status,
    ).toBe(200);
    const row = await env.DB.prepare(
      "SELECT apns_token, apns_sandbox FROM channels WHERE channel=?",
    )
      .bind(CH)
      .first();
    expect(row.apns_token).toBe(VALID_APNS_TOKEN);
    expect(row.apns_sandbox).toBe(1);
  });

  it("rejects malformed or path-traversal apns tokens with 400", async () => {
    for (const bad of ["short", "../evil/" + "a".repeat(64), "z".repeat(64), ""]) {
      const res = await call("POST", `/v1/channel/${CH}/apns`, {
        body: { token: bad, sandbox: true },
        headers: AUTH,
      });
      expect(res.status).toBe(400);
    }
  });

  it("suppresses duplicate apns push on idempotent retry and accepts insight category", async () => {
    // Generate a real P-256 PKCS8 key for providerJwt so sendPush reaches fetch.
    const kp = await crypto.subtle.generateKey(
      { name: "ECDSA", namedCurve: "P-256" },
      true,
      ["sign", "verify"],
    );
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
    let bin = "";
    for (const b of pkcs8) bin += String.fromCharCode(b);
    const pem = `-----BEGIN PRIVATE KEY-----\n${btoa(bin)}\n-----END PRIVATE KEY-----`;
    const pushEnv = {
      ...env,
      APNS_KEY: pem,
      APNS_KEY_ID: "KEYID12345",
      APNS_TEAM_ID: "TEAM123456",
      APNS_BUNDLE_ID: "dev.ccy.diting.ditingMobile",
    };

    const calls = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      calls.push({ url: String(url), body: JSON.parse(init.body) });
      return new Response(null, { status: 200 });
    });

    try {
      await call("POST", `/v1/channel/${CH}/apns`, {
        body: { token: VALID_APNS_TOKEN, sandbox: true },
        headers: AUTH,
      });

      const postOnce = async () => {
        const ctx = createExecutionContext();
        const req = new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "insight" },
          body: JSON.stringify({ ...envelope(1), v: 2 }),
        });
        const res = await worker.fetch(req, pushEnv, ctx);
        await waitOnExecutionContext(ctx);
        return res;
      };

      expect((await postOnce()).status).toBe(200);
      expect((await postOnce()).status).toBe(200); // idempotent retry
      expect(calls).toHaveLength(1);
      expect(calls[0].body.c).toBe("insight");
      expect(calls[0].body.aps.alert.body).toBe("Security or network check alert");
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("clears stale apns_token when APNs returns 410", async () => {
    const kp = await crypto.subtle.generateKey(
      { name: "ECDSA", namedCurve: "P-256" },
      true,
      ["sign", "verify"],
    );
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
    let bin = "";
    for (const b of pkcs8) bin += String.fromCharCode(b);
    const pem = `-----BEGIN PRIVATE KEY-----\n${btoa(bin)}\n-----END PRIVATE KEY-----`;
    const pushEnv = {
      ...env,
      APNS_KEY: pem,
      APNS_KEY_ID: "KEYID12345",
      APNS_TEAM_ID: "TEAM123456",
      APNS_BUNDLE_ID: "dev.ccy.diting.ditingMobile",
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      return new Response(JSON.stringify({ reason: "Unregistered" }), { status: 410 });
    });

    try {
      await call("POST", `/v1/channel/${CH}/apns`, {
        body: { token: VALID_APNS_TOKEN, sandbox: true },
        headers: AUTH,
      });
      const ctx = createExecutionContext();
      const req = new Request(`https://relay.test/v1/channel/${CH}`, {
        method: "POST",
        headers: AUTH,
        body: JSON.stringify(envelope(1)),
      });
      expect((await worker.fetch(req, pushEnv, ctx)).status).toBe(200);
      await waitOnExecutionContext(ctx);

      const row = await env.DB.prepare("SELECT apns_token FROM channels WHERE channel=?")
        .bind(CH)
        .first();
      expect(row.apns_token).toBeNull();
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("rejects oversized event and media bodies with 413", async () => {
    const bigEvent = { ...envelope(1), ct: "A".repeat(70 * 1024) };
    expect(
      (await call("POST", `/v1/channel/${CH}`, { body: bigEvent, headers: AUTH })).status,
    ).toBe(413);

    const bigMedia = { ...cmdEnv(1), ct: "A".repeat(520 * 1024) };
    expect(
      (await call("POST", `/v1/channel/${CH}/media`, { body: bigMedia, headers: AUTH })).status,
    ).toBe(413);
  });

  it("unpair deletes the channel and its envelopes and blocks TOFU resurrection", async () => {
    await store(1);
    expect((await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH })).status).toBe(200);
    const row = await env.DB.prepare("SELECT channel FROM channels WHERE channel=?")
      .bind(CH)
      .first();
    expect(row).toBeNull();
    // Subsequent write with the old token must fail 403 instead of recreating the channel.
    expect((await store(2)).status).toBe(403);
    const after = await env.DB.prepare("SELECT channel FROM channels WHERE channel=?")
      .bind(CH)
      .first();
    expect(after).toBeNull();
  });

  it("handles concurrent TOFU channel creation without 500", async () => {
    const [r1, r2] = await Promise.all([store(1), store(2)]);
    expect(r1.status).toBe(200);
    expect(r2.status).toBe(200);
  });
});

describe("channel presence (connected count)", () => {
  it("a pull registers presence; the desktop reads active >= 1", async () => {
    await store(1); // desktop POST binds the channel (TOFU) before phones pull
    await pull(0);
    const res = await presence();
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.active).toBe(1);
    expect(body.ttl_s).toBeGreaterThanOrEqual(60);
    expect(typeof body.as_of).toBe("string");
    // Count-only: no identity leaks into the response.
    expect(body).not.toHaveProperty("pullers");
    expect(JSON.stringify(body)).not.toContain("cf-connecting-ip");
  });

  it("distinct connections count separately; repeats from one do not", async () => {
    await store(1); // bind the channel first
    await pullFrom("1.1.1.1");
    await pullFrom("1.1.1.1"); // same puller — still one
    await pullFrom("2.2.2.2"); // different puller — two
    const body = await (await presence()).json();
    expect(body.active).toBe(2);
  });

  it("presence decays after the TTL window", async () => {
    await store(1); // bind the channel first
    await pull(0);
    expect((await (await presence()).json()).active).toBe(1);
    // Age the row past the 90s TTL.
    await env.DB.prepare("UPDATE presence SET last_seen=? WHERE channel=?")
      .bind(Math.floor(Date.now() / 1000) - 1000, CH)
      .run();
    expect((await (await presence()).json()).active).toBe(0);
  });

  it("polling presence does not itself register a puller", async () => {
    // The channel must exist first (presence is a read path → 404 otherwise).
    await store(1);
    await presence();
    await presence();
    expect((await (await presence()).json()).active).toBe(0);
  });

  it("presence requires the channel token", async () => {
    await store(1);
    const res = await presence({ "content-type": "application/json" }); // no bearer
    expect(res.status).toBe(401);
    const bad = await presence({ authorization: "Bearer wrong", "content-type": "application/json" });
    expect(bad.status).toBe(403);
  });

  it("unpair clears presence rows", async () => {
    await store(1); // bind the channel first
    await pull(0);
    await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH });
    const row = await env.DB.prepare("SELECT COUNT(*) AS n FROM presence WHERE channel=?")
      .bind(CH)
      .first();
    expect(row.n).toBe(0);
  });
});

// Remote-camera control/media plane. Envelopes carry v3; the relay stays
// blind (never reads `ct`). Queues are delete-on-delivery with short TTLs.
const cmdEnv = (seq) => ({ v: 3, ch: CH, seq, ts: "2026-05-20T12:00:00+08:00", n: "bg", ct: "Yw" });
const postCommand = (seq) =>
  call("POST", `/v1/channel/${CH}/command`, { body: cmdEnv(seq), headers: AUTH });
const drainCommand = () => call("GET", `/v1/channel/${CH}/command`, { headers: AUTH });
const postMedia = (seq) =>
  call("POST", `/v1/channel/${CH}/media`, { body: cmdEnv(seq), headers: AUTH });
const pullMedia = () => call("GET", `/v1/channel/${CH}/media`, { headers: AUTH });

describe("camera command queue (phone -> desktop)", () => {
  it("enqueues then drains in sequence order", async () => {
    expect((await postCommand(1)).status).toBe(200);
    expect((await postCommand(2)).status).toBe(200);
    const res = await drainCommand();
    expect(res.status).toBe(200);
    const { envelopes } = await res.json();
    expect(envelopes.map((e) => e.seq)).toEqual([1, 2]);
  });

  it("is delete-on-delivery: a second drain is empty", async () => {
    await postCommand(1);
    await drainCommand();
    const { envelopes } = await (await drainCommand()).json();
    expect(envelopes).toEqual([]);
  });

  it("excludes expired commands", async () => {
    await postCommand(1);
    await env.DB.prepare("UPDATE commands SET expiry=? WHERE channel=?")
      .bind(1, CH)
      .run();
    const { envelopes } = await (await drainCommand()).json();
    expect(envelopes).toEqual([]);
  });

  it("rejects an unsupported version on the command route", async () => {
    const res = await call("POST", `/v1/channel/${CH}/command`, {
      body: { ...cmdEnv(1), v: 5 },
      headers: AUTH,
    });
    expect(res.status).toBe(400);
  });

  it("replaces a colliding seq instead of silently dropping a restarted client's command", async () => {
    await postCommand(1);
    const replacement = { ...cmdEnv(1), ct: "bmV3LWNtZA" };
    expect(
      (await call("POST", `/v1/channel/${CH}/command`, { body: replacement, headers: AUTH }))
        .status,
    ).toBe(200);
    const { envelopes } = await (await drainCommand()).json();
    expect(envelopes).toHaveLength(1);
    expect(envelopes[0].ct).toBe("bmV3LWNtZA");
  });

  it("requires the channel token", async () => {
    await store(1); // bind
    const res = await call("GET", `/v1/channel/${CH}/command`, {
      headers: { authorization: "Bearer wrong", "content-type": "application/json" },
    });
    expect(res.status).toBe(403);
  });
});

describe("camera media queue (desktop -> phone)", () => {
  it("keeps only the latest frame (replace semantics) and deletes on delivery", async () => {
    await postMedia(1);
    await postMedia(2);
    const first = await (await pullMedia()).json();
    expect(first.envelopes.map((e) => e.seq)).toEqual([2]);
    const second = await (await pullMedia()).json();
    expect(second.envelopes).toEqual([]);
  });

  it("replaces older frames even across bursts so no stale backlog builds", async () => {
    for (let seq = 1; seq <= 12; seq++) await postMedia(seq);
    const { envelopes } = await (await pullMedia()).json();
    expect(envelopes.map((e) => e.seq)).toEqual([12]);
    const rest = await (await pullMedia()).json();
    expect(rest.envelopes).toEqual([]);
  });

  it("excludes expired frames", async () => {
    await postMedia(1);
    await env.DB.prepare("UPDATE media SET expiry=? WHERE channel=?").bind(1, CH).run();
    const { envelopes } = await (await pullMedia()).json();
    expect(envelopes).toEqual([]);
  });
});

describe("scheduled cron cleanup", () => {
  it("prunes expired rows across envelopes, commands, media, and presence while keeping live rows", async () => {
    await store(1);
    await store(2);
    await postCommand(1);
    await postMedia(1);
    await pullFrom("1.1.1.1");
    await pullFrom("2.2.2.2");

    // Expire seq 1 envelope, command 1, media 1, and one presence row.
    await env.DB.prepare("UPDATE envelopes SET expiry=1 WHERE channel=? AND seq=1")
      .bind(CH)
      .run();
    await env.DB.prepare("UPDATE commands SET expiry=1 WHERE channel=?").bind(CH).run();
    await env.DB.prepare("UPDATE media SET expiry=1 WHERE channel=?").bind(CH).run();
    await env.DB.prepare(
      "UPDATE presence SET last_seen=1 WHERE rowid = (SELECT MIN(rowid) FROM presence WHERE channel=?)",
    )
      .bind(CH)
      .run();

    const ctx = createExecutionContext();
    await worker.scheduled({}, env, ctx);
    await waitOnExecutionContext(ctx);

    const envCount = await env.DB.prepare("SELECT COUNT(*) AS n FROM envelopes").first();
    const cmdCount = await env.DB.prepare("SELECT COUNT(*) AS n FROM commands").first();
    const medCount = await env.DB.prepare("SELECT COUNT(*) AS n FROM media").first();
    const presCount = await env.DB.prepare("SELECT COUNT(*) AS n FROM presence").first();
    expect(envCount.n).toBe(1);
    expect(cmdCount.n).toBe(0);
    expect(medCount.n).toBe(0);
    expect(presCount.n).toBe(1);
  });
});

describe("unpair clears the camera queues", () => {
  it("drops commands and media on unpair", async () => {
    await postCommand(1);
    await postMedia(1);
    await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH });
    const cmd = await env.DB.prepare("SELECT COUNT(*) AS n FROM commands WHERE channel=?")
      .bind(CH).first();
    const med = await env.DB.prepare("SELECT COUNT(*) AS n FROM media WHERE channel=?")
      .bind(CH).first();
    expect(cmd.n).toBe(0);
    expect(med.n).toBe(0);
  });
});

describe("multi-device APNs, NSE mutable-content & silent header", () => {
  async function makePushEnv() {
    const kp = await crypto.subtle.generateKey(
      { name: "ECDSA", namedCurve: "P-256" },
      true,
      ["sign", "verify"],
    );
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
    let bin = "";
    for (const b of pkcs8) bin += String.fromCharCode(b);
    const pem = `-----BEGIN PRIVATE KEY-----\n${btoa(bin)}\n-----END PRIVATE KEY-----`;
    return {
      ...env,
      APNS_KEY: pem,
      APNS_KEY_ID: "KEYID12345",
      APNS_TEAM_ID: "TEAM123456",
      APNS_BUNDLE_ID: "dev.ccy.diting.ditingMobile",
    };
  }

  it("fans out mutable-content time-sensitive pushes to multiple devices and prunes only stale tokens", async () => {
    const pushEnv = await makePushEnv();
    const tokenA = "a".repeat(64);
    const tokenB = "b".repeat(64);

    await call("POST", `/v1/channel/${CH}/apns`, {
      body: { token: tokenA, sandbox: true },
      headers: AUTH,
    });
    await call("POST", `/v1/channel/${CH}/apns`, {
      body: { token: tokenB, sandbox: false },
      headers: AUTH,
    });

    const delivered = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      delivered.push({ url: u, body: JSON.parse(init.body) });
      if (u.endsWith(tokenA)) {
        return new Response(JSON.stringify({ reason: "Unregistered" }), { status: 410 });
      }
      return new Response(null, { status: 200 });
    });

    try {
      const ctx = createExecutionContext();
      const req = new Request(`https://relay.test/v1/channel/${CH}`, {
        method: "POST",
        headers: { ...AUTH, "x-diting-category": "insight" },
        body: JSON.stringify({
          ...envelope(1),
          v: 2,
          push: { category: "insight", critical: true },
        }),
      });
      expect((await worker.fetch(req, pushEnv, ctx)).status).toBe(200);
      await waitOnExecutionContext(ctx);

      expect(delivered).toHaveLength(2);
      for (const item of delivered) {
        expect(item.body.aps["mutable-content"]).toBe(1);
        expect(item.body.aps["interruption-level"]).toBe("time-sensitive");
        expect(item.body.seq).toBe(1);
        expect(item.body.ch).toBe(CH);
      }

      // Non-critical insight must stay "active", not break Focus/Sleep as time-sensitive.
      const ctx2 = createExecutionContext();
      const req2 = new Request(`https://relay.test/v1/channel/${CH}`, {
        method: "POST",
        headers: { ...AUTH, "x-diting-category": "insight" },
        body: JSON.stringify({ ...envelope(2), v: 2, push: { category: "insight" } }),
      });
      expect((await worker.fetch(req2, pushEnv, ctx2)).status).toBe(200);
      await waitOnExecutionContext(ctx2);
      expect(delivered).toHaveLength(3);
      expect(delivered[2].body.aps["interruption-level"]).toBe("active");

      const remaining = await env.DB.prepare("SELECT token FROM push_devices WHERE channel=?")
        .bind(CH)
        .all();
      expect(remaining.results.map((r) => r.token)).toEqual([tokenB]);
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("skips APNs push when X-Diting-Silent: 1 is set", async () => {
    const pushEnv = await makePushEnv();
    await call("POST", `/v1/channel/${CH}/apns`, {
      body: { token: VALID_APNS_TOKEN, sandbox: true },
      headers: AUTH,
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      return new Response(null, { status: 200 });
    });
    try {
      const ctx = createExecutionContext();
      const req = new Request(`https://relay.test/v1/channel/${CH}`, {
        method: "POST",
        headers: { ...AUTH, "x-diting-silent": "1" },
        body: JSON.stringify(envelope(1)),
      });
      expect((await worker.fetch(req, pushEnv, ctx)).status).toBe(200);
      await waitOnExecutionContext(ctx);
      expect(fetchSpy).not.toHaveBeenCalled();
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("sets channel-scoped apns-collapse-id on non-critical pushes and omits it on critical threats", async () => {
    const pushEnv = await makePushEnv();
    await call("POST", `/v1/channel/${CH}/apns`, {
      body: { token: VALID_APNS_TOKEN, sandbox: true },
      headers: AUTH,
    });
    const calls = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      calls.push(init.headers);
      return new Response(null, { status: 200 });
    });
    try {
      const ctx1 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "link" },
          body: JSON.stringify(envelope(1)),
        }),
        pushEnv,
        ctx1,
      );
      await waitOnExecutionContext(ctx1);

      const ctx2 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "insight" },
          body: JSON.stringify({ ...envelope(2), v: 2, push: { category: "insight", critical: false } }),
        }),
        pushEnv,
        ctx2,
      );
      await waitOnExecutionContext(ctx2);

      const ctx3 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "insight" },
          body: JSON.stringify({ ...envelope(3), v: 2, push: { category: "insight", critical: true } }),
        }),
        pushEnv,
        ctx3,
      );
      await waitOnExecutionContext(ctx3);

      expect(calls).toHaveLength(3);
      expect(calls[0]["apns-collapse-id"]).toBe(`diting-${CH}-link`);
      expect(calls[1]["apns-collapse-id"]).toBe(`diting-${CH}-insight`);
      expect(calls[2]["apns-collapse-id"]).toBeUndefined();
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("enforces zero-PII per-device APNs push prefs (categories, critical_only, cooldown, pause)", async () => {
    const pushEnv = await makePushEnv();
    await call("POST", `/v1/channel/${CH}/apns`, {
      body: {
        token: VALID_APNS_TOKEN,
        sandbox: true,
        prefs: {
          enabled: true,
          categories: ["lan"],
          cooldown_s: 900,
        },
      },
      headers: AUTH,
    });
    const delivered = [];
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      delivered.push(JSON.parse(init.body));
      return new Response(null, { status: 200 });
    });
    try {
      // 1. Disallowed category (`env` / RF) -> stored in D1, 0 APNs pushes
      const ctx1 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "env" },
          body: JSON.stringify(envelope(1)),
        }),
        pushEnv,
        ctx1,
      );
      await waitOnExecutionContext(ctx1);
      expect(delivered).toHaveLength(0);

      // 2. Allowed category (`lan`) -> 1st push delivered, 2nd within 900s cooldown suppressed
      for (const seq of [2, 3]) {
        const ctx = createExecutionContext();
        await worker.fetch(
          new Request(`https://relay.test/v1/channel/${CH}`, {
            method: "POST",
            headers: { ...AUTH, "x-diting-category": "lan" },
            body: JSON.stringify(envelope(seq)),
          }),
          pushEnv,
          ctx,
        );
        await waitOnExecutionContext(ctx);
      }
      expect(delivered).toHaveLength(1);
      expect(delivered[0].seq).toBe(2);

      // 3. Critical security threat bypasses category filter & cooldown
      const ctx4 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "insight" },
          body: JSON.stringify({ ...envelope(4), v: 2, push: { category: "insight", critical: true } }),
        }),
        pushEnv,
        ctx4,
      );
      await waitOnExecutionContext(ctx4);
      expect(delivered).toHaveLength(2);
      expect(delivered[1].seq).toBe(4);

      // 4. Pausing / disabling suppresses even critical pushes while storing envelopes
      await call("POST", `/v1/channel/${CH}/apns`, {
        body: {
          token: VALID_APNS_TOKEN,
          sandbox: true,
          prefs: { enabled: false },
        },
        headers: AUTH,
      });
      const ctx5 = createExecutionContext();
      await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: { ...AUTH, "x-diting-category": "insight" },
          body: JSON.stringify({ ...envelope(5), v: 2, push: { category: "insight", critical: true } }),
        }),
        pushEnv,
        ctx5,
      );
      await waitOnExecutionContext(ctx5);
      expect(delivered).toHaveLength(2);

      const stored = await env.DB.prepare("SELECT COUNT(*) AS n FROM envelopes WHERE channel=?")
        .bind(CH)
        .first();
      expect(stored.n).toBe(5);
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it("honours bounded ?limit=<N> query parameter on pull", async () => {
    for (let s = 1; s <= 5; s++) {
      await store(s);
    }
    const res = await call("GET", `/v1/channel/${CH}?since=0&limit=2`, { headers: AUTH });
    expect(res.status).toBe(200);
    const data = await res.json();
    expect(data.envelopes.map((e) => e.seq)).toEqual([1, 2]);
    expect(data.cursor).toBe(2);

    // Invalid / non-positive limit falls back cleanly to max pull.
    const resAll = await call("GET", `/v1/channel/${CH}?since=0&limit=0`, { headers: AUTH });
    expect((await resAll.json()).envelopes).toHaveLength(5);
  });
});

describe("Durable Object WebSocket hub (/v1/channel/:id/ws)", () => {
  async function connectWs(role = "mobile", headers = AUTH) {
    const ctx = createExecutionContext();
    const req = new Request(`https://relay.test/v1/channel/${CH}/ws?role=${role}`, {
      method: "GET",
      headers: { ...headers, upgrade: "websocket" },
    });
    const res = await worker.fetch(req, env, ctx);
    await waitOnExecutionContext(ctx);
    return res;
  }

  function nextJson(ws) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("ws timeout")), 2000);
      const onMsg = (ev) => {
        clearTimeout(timer);
        ws.removeEventListener("message", onMsg);
        resolve(JSON.parse(ev.data));
      };
      ws.addEventListener("message", onMsg);
    });
  }

  it("rejects non-upgrade with 426 and bad bearer with 403", async () => {
    await store(1);
    const nonUpgrade = await call("GET", `/v1/channel/${CH}/ws`, { headers: AUTH });
    expect(nonUpgrade.status).toBe(426);
    const badAuth = await connectWs("mobile", { authorization: "Bearer wrong" });
    expect(badAuth.status).toBe(403);
  });

  it("broadcasts stored events/media to mobile WS, commands to desktop WS, reports presence, and closes on unpair", async () => {
    const mobRes = await connectWs("mobile");
    expect(mobRes.status).toBe(101);
    const mobWs = mobRes.webSocket;
    mobWs.accept();

    const deskRes = await connectWs("desktop");
    expect(deskRes.status).toBe(101);
    const deskWs = deskRes.webSocket;
    deskWs.accept();

    // Ping/pong directly inside DO.
    const pongP = nextJson(mobWs);
    mobWs.send(JSON.stringify({ type: "ping" }));
    const pong = await pongP;
    expect(pong.type).toBe("pong");

    // Mobile WS shows up in /presence even with zero HTTP pulls.
    const pres = await (await presence()).json();
    expect(pres.active).toBeGreaterThanOrEqual(1);
    expect(pres.ws_active).toBe(1);

    // HTTP POST event -> mobile WS receives sealed event frame.
    const evP = nextJson(mobWs);
    expect((await store(1)).status).toBe(200);
    const evMsg = await evP;
    expect(evMsg.kind).toBe("event");
    expect(evMsg.envelope.seq).toBe(1);

    // HTTP POST command -> desktop WS receives sealed command frame.
    const cmdP = nextJson(deskWs);
    expect((await postCommand(10)).status).toBe(200);
    const cmdMsg = await cmdP;
    expect(cmdMsg.kind).toBe("command");
    expect(cmdMsg.envelope.seq).toBe(10);

    // HTTP POST media -> mobile WS receives sealed media frame.
    const medP = nextJson(mobWs);
    expect((await postMedia(20)).status).toBe(200);
    const medMsg = await medP;
    expect(medMsg.kind).toBe("media");
    expect(medMsg.envelope.seq).toBe(20);

    // DELETE unpair -> notifies and closes sockets cleanly.
    const unpairP = nextJson(mobWs);
    expect((await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH })).status).toBe(200);
    const unpairMsg = await unpairP;
    expect(unpairMsg.kind).toBe("unpair");
    mobWs.close();
    deskWs.close();
  });

  it("drops malformed WS relay messages and accepts valid direct command envelopes", async () => {
    const mobRes = await connectWs("mobile");
    const mobWs = mobRes.webSocket;
    mobWs.accept();
    const deskRes = await connectWs("desktop");
    const deskWs = deskRes.webSocket;
    deskWs.accept();

    // Malformed envelope (missing required fields) must be ignored, while a
    // subsequent valid command envelope arrives cleanly.
    const cmdP = nextJson(deskWs);
    mobWs.send(JSON.stringify({ kind: "command", envelope: { bad: true } }));
    mobWs.send(JSON.stringify({ kind: "command", envelope: envelope(99) }));
    const received = await cmdP;
    expect(received.kind).toBe("command");
    expect(received.envelope.seq).toBe(99);
    mobWs.close();
    deskWs.close();
  });
});

describe("Round 3 relay hardening", () => {
  it("returns 400 on malformed percent-encoding in channel id", async () => {
    const res = await call("GET", "/v1/channel/%E0%A4%A", { headers: AUTH });
    expect(res.status).toBe(400);
  });

  it("prunes stale push_devices in scheduled cleanup", async () => {
    await call("POST", `/v1/channel/${CH}/apns`, {
      body: { token: VALID_APNS_TOKEN, sandbox: true },
      headers: AUTH,
    });
    await env.DB.prepare("UPDATE push_devices SET updated=1 WHERE channel=?")
      .bind(CH)
      .run();
    const ctx = createExecutionContext();
    await worker.scheduled({}, env, ctx);
    await waitOnExecutionContext(ctx);
    const left = await env.DB.prepare("SELECT COUNT(*) AS n FROM push_devices WHERE channel=?")
      .bind(CH)
      .first();
    expect(left.n).toBe(0);
    const chRow = await env.DB.prepare("SELECT apns_token FROM channels WHERE channel=?")
      .bind(CH)
      .first();
    expect(chRow.apns_token).toBeNull();
  });

  it("prunes abandoned 90-day channels with zero active rows while keeping active channels", async () => {
    // Insert an abandoned 90-day-old channel alongside live `CH`.
    const oldCh = "00112233445566778899aabbccddeeff";
    await env.DB.prepare(
      "INSERT INTO channels (channel, token_hash, created) VALUES (?, 'th', 1)",
    )
      .bind(oldCh)
      .run();
    await store(1); // keeps CH alive via envelopes

    const ctx = createExecutionContext();
    await worker.scheduled({}, env, ctx);
    await waitOnExecutionContext(ctx);

    const abandoned = await env.DB.prepare("SELECT COUNT(*) AS n FROM channels WHERE channel=?")
      .bind(oldCh)
      .first();
    const active = await env.DB.prepare("SELECT COUNT(*) AS n FROM channels WHERE channel=?")
      .bind(CH)
      .first();
    expect(abandoned.n).toBe(0);
    expect(active.n).toBe(1);
  });

  it("truncates oversized APNs push detail cleanly", async () => {
    const { buildPushPayload } = await import("../src/apns.js");
    const longDetail = "x".repeat(400);
    const payload = buildPushPayload(CH, "insight", longDetail);
    expect(payload.aps.alert.body.length).toBeLessThanOrEqual(256);
    expect(payload.aps.alert.body.endsWith("…")).toBe(true);
  });
});

describe("Round 5 relay hardening", () => {
  it("returns 403 on GET after DELETE unpair (revoked_channels tombstone)", async () => {
    expect((await call("POST", `/v1/channel/${CH}`, { body: envelope(1), headers: AUTH })).status).toBe(200);
    expect((await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH })).status).toBe(200);
    const res = await call("GET", `/v1/channel/${CH}?since=0`, { headers: AUTH });
    expect(res.status).toBe(403);
  });

  it("rejects unauthenticated POST with 401 before JSON parsing, rejects trailing segments, and clamps negative since", async () => {
    const unauth = await call("POST", `/v1/channel/${CH}`, { body: "not-json" });
    expect(unauth.status).toBe(401);

    const extra = await call("GET", `/v1/channel/${CH}/presence/extra`, { headers: AUTH });
    expect(extra.status).toBe(404);

    expect((await call("POST", `/v1/channel/${CH}`, { body: envelope(1), headers: AUTH })).status).toBe(200);
    const pullRes = await call("GET", `/v1/channel/${CH}?since=-10`, { headers: AUTH });
    expect(pullRes.status).toBe(200);
    const pullBody = await pullRes.json();
    expect(pullBody.cursor).toBe(1);
  });

  it("short-circuits APNs push cleanly when secrets are unconfigured", async () => {
    const { sendPush, buildPushPayload } = await import("../src/apns.js");
    const token = "a".repeat(64);
    const res = await sendPush({}, token, false, buildPushPayload(CH, "insight", "test"));
    expect(res).toEqual({ status: 0, reason: "ApnsUnconfigured", stale: false });
  });
});

describe("Wave 11 relay hardening", () => {
  it("streams body limit and rejects oversized chunked payloads with 413 without Content-Length", async () => {
    const bigChunk = new TextEncoder().encode("x".repeat(70 * 1024));
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(bigChunk);
        controller.close();
      },
    });
    const ctx = createExecutionContext();
    const req = new Request(`https://relay.test/v1/channel/${CH}`, {
      method: "POST",
      headers: { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" },
      body: stream,
    });
    const res = await worker.fetch(req, env, ctx);
    await waitOnExecutionContext(ctx);
    expect(res.status).toBe(413);
  });

  it("blocks revoked channels on POST, GET, and WS upgrade even if channels row was re-inserted", async () => {
    expect((await store(1)).status).toBe(200);
    expect((await call("DELETE", `/v1/channel/${CH}`, { headers: AUTH })).status).toBe(200);
    expect((await store(2)).status).toBe(403);
    expect((await pull(0)).status).toBe(403);
    // Simulate a stray channels row co-existing with revoked_channels: GET must still 403.
    const h = await tokenHash(TOKEN);
    await env.DB.prepare("INSERT INTO channels (channel, token_hash, created) VALUES (?, ?, ?)")
      .bind(CH, h, 1)
      .run();
    expect((await pull(0)).status).toBe(403);
    // ChannelHub must reject WS upgrade with 403 after unpair.
    const wsRes = await call("GET", `/v1/channel/${CH}/ws?role=mobile`, {
      headers: { authorization: `Bearer ${TOKEN}`, upgrade: "websocket" },
    });
    expect(wsRes.status).toBe(403);
  });

  it("lowercases APNs tokens and caps push_devices at 16 per channel", async () => {
    const upper = "A".repeat(64);
    const lower = "a".repeat(64);
    expect((await call("POST", `/v1/channel/${CH}/apns`, { body: { token: upper }, headers: AUTH })).status).toBe(200);
    expect((await call("POST", `/v1/channel/${CH}/apns`, { body: { token: lower }, headers: AUTH })).status).toBe(200);
    const dedup = await env.DB.prepare("SELECT token FROM push_devices WHERE channel=?")
      .bind(CH)
      .all();
    expect(dedup.results.map((r) => r.token)).toEqual([lower]);

    for (let i = 0; i < 20; i++) {
      const tok = i.toString(16).padStart(64, "b");
      const res = await call("POST", `/v1/channel/${CH}/apns`, {
        body: { token: tok },
        headers: AUTH,
      });
      expect(res.status).toBe(200);
    }
    const capped = await env.DB.prepare("SELECT COUNT(*) AS n FROM push_devices WHERE channel=?")
      .bind(CH)
      .first();
    expect(capped.n).toBeLessThanOrEqual(16);
  });

  it("overwrites expired (channel, seq) collisions, rejects unsafe seq, whitespace bearer, and oversized channelId", async () => {
    expect((await store(1)).status).toBe(200);
    // Expire seq 1 in D1 without running prune.
    await env.DB.prepare("UPDATE envelopes SET expiry=1 WHERE channel=? AND seq=1")
      .bind(CH)
      .run();
    const fresh = { ...envelope(1), ct: "bmV3X2NpcGhlcg" };
    expect((await call("POST", `/v1/channel/${CH}`, { body: fresh, headers: AUTH })).status).toBe(200);
    const pulled = await (await pull(0)).json();
    expect(pulled.envelopes).toHaveLength(1);
    expect(pulled.envelopes[0].ct).toBe("bmV3X2NpcGhlcg");

    // Unsafe integer seq (> MAX_SAFE_INTEGER) rejected with 400
    const badSeq = await call("POST", `/v1/channel/${CH}`, {
      body: { ...envelope(1), seq: 1e20 },
      headers: AUTH,
    });
    expect(badSeq.status).toBe(400);

    // Whitespace-only bearer rejected with 401
    const wsBearer = await call("GET", `/v1/channel/${CH}`, {
      headers: { authorization: "Bearer    " },
    });
    expect(wsBearer.status).toBe(401);

    // Oversized channel id (> 128 chars) rejected with 400
    const longCh = "c".repeat(129);
    const longRes = await call("GET", `/v1/channel/${longCh}`, { headers: AUTH });
    expect(longRes.status).toBe(400);

    // Surrogate-pair safe APNs push truncation (no lone surrogate)
    const { buildPushPayload } = await import("../src/apns.js");
    const emojiDetail = "😀".repeat(260);
    const p = buildPushPayload(CH, "ble", emojiDetail);
    expect([...p.aps.alert.body].length).toBe(256);
    expect(/[\uD800-\uDFFF]/.test(p.aps.alert.body.replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g, ""))).toBe(false);

    // Health endpoints (`GET /` and `GET /healthz`) succeed for Menu Bar probes
    const rootHealth = await call("GET", "/");
    expect(rootHealth.status).toBe(200);
    const healthz = await call("GET", "/healthz");
    expect(healthz.status).toBe(200);
    expect((await healthz.json()).ok).toBe(true);
  });
});

describe("SQL migrations, APNs JWT lifecycle, ChannelHub WS bounds & drain atomicity", () => {
  it("applies all 6 real SQL migrations including prune & expiry indexes", async () => {
    const idxRows = await env.DB.prepare(
      "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'",
    ).all();
    const names = new Set(idxRows.results.map((r) => r.name));
    for (const expected of [
      "idx_env_channel_seq",
      "idx_env_expiry",
      "idx_presence_channel_seen",
      "idx_cmd_channel_seq",
      "idx_media_channel_seq",
      "idx_push_devices_channel",
      "idx_revoked_channels_at",
      "idx_presence_last_seen",
      "idx_push_devices_updated",
      "idx_envelopes_channel_expiry",
    ]) {
      expect(names.has(expected)).toBe(true);
    }
  });

  it("reuses cached ES256 APNs JWT, invalidates cache on 403, and prunes only stale 400/410 reasons", async () => {
    const { sendPush, buildPushPayload, _resetJwtCache } = await import("../src/apns.js");
    _resetJwtCache();

    const kp = await crypto.subtle.generateKey(
      { name: "ECDSA", namedCurve: "P-256" },
      true,
      ["sign", "verify"],
    );
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
    let bin = "";
    for (const b of pkcs8) bin += String.fromCharCode(b);
    const pem = `-----BEGIN PRIVATE KEY-----\n${btoa(bin)}\n-----END PRIVATE KEY-----`;
    const pushEnv = {
      ...env,
      APNS_KEY: pem,
      APNS_KEY_ID: "KEYID99999",
      APNS_TEAM_ID: "TEAM999999",
      APNS_BUNDLE_ID: "dev.ccy.diting.ditingMobile",
    };

    const signSpy = vi.spyOn(crypto.subtle, "sign");
    let nextStatus = 200;
    let nextReason = "";
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const u = String(url);
      if (u.endsWith("b".repeat(64))) {
        return new Response(JSON.stringify({ reason: "BadDeviceToken" }), { status: 400 });
      }
      if (u.endsWith("c".repeat(64))) {
        return new Response(JSON.stringify({ reason: "BadCollapseId" }), { status: 400 });
      }
      if (u.endsWith("d".repeat(64))) {
        return new Response("upstream error", { status: 500 });
      }
      return new Response(
        nextReason ? JSON.stringify({ reason: nextReason }) : null,
        { status: nextStatus },
      );
    });

    try {
      const p = buildPushPayload(CH, "insight", "test");
      const r1 = await sendPush(pushEnv, VALID_APNS_TOKEN, true, p);
      const r2 = await sendPush(pushEnv, VALID_APNS_TOKEN, true, p);
      expect(r1.status).toBe(200);
      expect(r2.status).toBe(200);
      expect(signSpy).toHaveBeenCalledTimes(1); // second call reused cached ES256 JWT

      // HTTP 403 ExpiredProviderToken must invalidate _cachedJwt without marking device token stale
      nextStatus = 403;
      nextReason = "ExpiredProviderToken";
      const r403 = await sendPush(pushEnv, VALID_APNS_TOKEN, true, p);
      expect(r403.status).toBe(403);
      expect(r403.stale).toBe(false);

      nextStatus = 200;
      nextReason = "";
      const rAfter403 = await sendPush(pushEnv, VALID_APNS_TOKEN, true, p);
      expect(rAfter403.status).toBe(200);
      expect(signSpy).toHaveBeenCalledTimes(2); // re-signed fresh JWT after 403 invalidation

      // Register 3 tokens: 'b'*64 (400 BadDeviceToken -> pruned), 'c'*64 (400 BadCollapseId -> kept), 'd'*64 (500 -> kept)
      for (const tok of ["b".repeat(64), "c".repeat(64), "d".repeat(64)]) {
        const regCtx = createExecutionContext();
        const regRes = await worker.fetch(
          new Request(`https://relay.test/v1/channel/${CH}/apns`, {
            method: "POST",
            headers: AUTH,
            body: JSON.stringify({ token: tok, sandbox: true }),
          }),
          pushEnv,
          regCtx,
        );
        await waitOnExecutionContext(regCtx);
        expect(regRes.status).toBe(200);
      }

      const postCtx = createExecutionContext();
      const postRes = await worker.fetch(
        new Request(`https://relay.test/v1/channel/${CH}`, {
          method: "POST",
          headers: AUTH,
          body: JSON.stringify({
            ...envelope(1),
            push: { body: "Gateway check", category: "insight" },
          }),
        }),
        pushEnv,
        postCtx,
      );
      await waitOnExecutionContext(postCtx);
      expect(postRes.status).toBe(200);

      const remaining = await env.DB.prepare(
        "SELECT token FROM push_devices WHERE channel=? ORDER BY token ASC",
      )
        .bind(CH)
        .all();
      expect(remaining.results.map((r) => r.token)).toEqual([
        "c".repeat(64),
        "d".repeat(64),
      ]);
    } finally {
      fetchSpy.mockRestore();
      signSpy.mockRestore();
      _resetJwtCache();
    }
  });

  it("enforces ChannelHub WS cross-channel spoofing rejection, 64/512 KiB size caps, and safe close codes", async () => {
    await store(1);
    const deskRes = await call("GET", `/v1/channel/${CH}/ws?role=desktop`, {
      headers: { authorization: `Bearer ${TOKEN}`, upgrade: "websocket" },
    });
    const mobRes = await call("GET", `/v1/channel/${CH}/ws?role=mobile`, {
      headers: { authorization: `Bearer ${TOKEN}`, upgrade: "websocket" },
    });
    expect(deskRes.status).toBe(101);
    expect(mobRes.status).toBe(101);

    const deskWs = deskRes.webSocket;
    const mobWs = mobRes.webSocket;
    deskWs.accept();
    mobWs.accept();

    const deskInbox = [];
    const mobInbox = [];
    deskWs.addEventListener("message", (ev) => deskInbox.push(JSON.parse(ev.data)));
    mobWs.addEventListener("message", (ev) => mobInbox.push(JSON.parse(ev.data)));

    // 1. Ping -> Pong
    mobWs.send(JSON.stringify({ type: "ping" }));
    await vi.waitFor(
      () => {
        expect(mobInbox.some((m) => m.type === "pong")).toBe(true);
      },
      { timeout: 2000 },
    );

    // 2. Cross-channel spoofing (`ch: "other-chan"`) must be dropped silently
    mobWs.send(
      JSON.stringify({
        kind: "command",
        envelope: { ...envelope(2), ch: "other-chan" },
      }),
    );
    // 3. Oversized command (> 64 KiB + 2 KiB) must be dropped silently
    mobWs.send(
      JSON.stringify({
        kind: "command",
        envelope: { ...envelope(3), ct: "x".repeat(70 * 1024) },
      }),
    );
    // 4. Valid command (<= 64 KiB) is relayed to desktop
    mobWs.send(
      JSON.stringify({
        kind: "command",
        envelope: { ...envelope(4), ct: "dmFsaWRfY21k" },
      }),
    );

    // 5. Oversized media (> 512 KiB + 2 KiB) is dropped, valid 100 KiB media is relayed to mobile
    deskWs.send(
      JSON.stringify({
        kind: "media",
        envelope: { ...envelope(5), ct: "m".repeat(520 * 1024) },
      }),
    );
    deskWs.send(
      JSON.stringify({
        kind: "media",
        envelope: { ...envelope(6), ct: "m".repeat(100 * 1024) },
      }),
    );

    await vi.waitFor(
      () => {
        expect(deskInbox.filter((m) => m.kind === "command").map((m) => m.envelope.seq)).toEqual([4]);
        expect(mobInbox.filter((m) => m.kind === "media").map((m) => m.envelope.seq)).toEqual([6]);
      },
      { timeout: 2000 },
    );

    deskWs.close(1000, "done");
    mobWs.close(4001, "custom close");
  });

  it("drains commands without leaving duplicate or orphaned rows under concurrent GETs", async () => {
    for (const seq of [1, 2, 3]) {
      const r = await postCommand(seq);
      expect(r.status).toBe(200);
    }

    const [resA, resB] = await Promise.all([drainCommand(), drainCommand()]);
    expect(resA.status).toBe(200);
    expect(resB.status).toBe(200);
    const bodyA = await resA.json();
    const bodyB = await resB.json();
    const combinedSeqs = [
      ...bodyA.envelopes.map((e) => e.seq),
      ...bodyB.envelopes.map((e) => e.seq),
    ];
    expect(new Set(combinedSeqs)).toEqual(new Set([1, 2, 3]));
    expect(combinedSeqs).toHaveLength(3);

    const after = await (await drainCommand()).json();
    expect(after.envelopes).toEqual([]);
  });
});
