// Per-channel Durable Object WebSocket hub (Hibernatable WebSockets API).
//
// Each paired channel gets one deterministic ChannelHub instance keyed by
// channelId. The Worker authorizes the Bearer token against D1 before
// forwarding Upgrade requests or broadcast calls here, so the hub stays
// completely blind to plaintext and never holds channel keys.

import { DurableObject } from "cloudflare:workers";

const VALID_ROLES = new Set(["desktop", "mobile"]);
const SUPPORTED_VERSIONS = new Set([1, 2, 3, 4]);
const MAX_WS_COMMAND_BYTES = 64 * 1024;
const MAX_WS_MEDIA_BYTES = 512 * 1024;
const WS_WRAPPER_HEADROOM_BYTES = 2048;

function isValidSealedEnvelope(env, expectedChannel) {
  if (!env || typeof env !== "object" || Array.isArray(env)) return false;
  if (!SUPPORTED_VERSIONS.has(env.v)) return false;
  if (typeof env.ch !== "string" || !env.ch) return false;
  if (expectedChannel && env.ch !== expectedChannel) return false;
  if (!Number.isSafeInteger(env.seq) || env.seq < 1) return false;
  for (const k of ["ts", "n", "ct"]) {
    if (typeof env[k] !== "string" || !env[k]) return false;
  }
  return true;
}

function extractChannelId(url) {
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts.length >= 3 && parts[0] === "v1" && parts[1] === "channel") {
    try {
      return decodeURIComponent(parts[2]);
    } catch {
      return null;
    }
  }
  return null;
}

export class ChannelHub extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (request.headers.get("upgrade")?.toLowerCase() === "websocket") {
      if (await this.ctx.storage.get("revoked")) {
        return new Response(JSON.stringify({ error: "channel revoked" }), {
          status: 403,
          headers: { "content-type": "application/json" },
        });
      }
      const rawRole = url.searchParams.get("role") || "mobile";
      const role = VALID_ROLES.has(rawRole) ? rawRole : "mobile";
      const channelId = extractChannelId(url);
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.ctx.acceptWebSocket(server, [role]);
      if (channelId) {
        server.serializeAttachment({ role, channelId });
      }
      return new Response(null, { status: 101, webSocket: client });
    }
    return new Response("not found", { status: 404 });
  }

  /** Broadcast a sealed envelope JSON message to connected sockets matching
   * `targetRole` ("mobile" | "desktop" | undefined for all). */
  async broadcast(kind, envelope, targetRole) {
    const sockets = targetRole
      ? this.ctx.getWebSockets(targetRole)
      : this.ctx.getWebSockets();
    if (!sockets.length) return 0;
    const payload = JSON.stringify({ kind, envelope });
    let delivered = 0;
    for (const ws of sockets) {
      try {
        ws.send(payload);
        delivered++;
      } catch {
        try {
          ws.close(1011, "send failed");
        } catch {}
      }
    }
    return delivered;
  }

  /** Count live WebSockets tagged with `role` (default "mobile"). */
  async activeCount(role = "mobile") {
    return this.ctx.getWebSockets(role).length;
  }

  /** Close every active socket on this channel (used on unpair) and mark
   * the hub revoked in durable storage so racing WS upgrades cannot attach. */
  async closeAll(reason = "channel unpaired") {
    await this.ctx.storage.put("revoked", true);
    const sockets = this.ctx.getWebSockets();
    const safeReason = typeof reason === "string" ? reason.slice(0, 100) : "";
    for (const ws of sockets) {
      try {
        ws.send(JSON.stringify({ kind: "unpair" }));
      } catch {}
      try {
        ws.close(1000, safeReason);
      } catch {}
    }
    return sockets.length;
  }

  async webSocketMessage(ws, message) {
    if (await this.ctx.storage.get("revoked")) {
      try {
        ws.close(1000, "channel unpaired");
      } catch {}
      return;
    }
    if (typeof message !== "string") return;
    if (message.length > MAX_WS_MEDIA_BYTES + 2048) return;
    let msg;
    try {
      msg = JSON.parse(message);
    } catch {
      return;
    }
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "ping") {
      try {
        ws.send(JSON.stringify({ type: "pong", ts: Date.now() }));
      } catch {}
      return;
    }
    // Optional direct blind relay of sealed media/command envelopes over WSS
    // to peer role sockets (same channel only; opaque ciphertext).
    const meta = typeof ws.deserializeAttachment === "function"
      ? ws.deserializeAttachment()
      : null;
    const expectedChannel = meta && typeof meta.channelId === "string" && meta.channelId
      ? meta.channelId
      : null;
    // Fail closed if the socket lacks a channel attachment so an unattached
    // hibernated socket can never bypass per-channel envelope verification.
    if (!expectedChannel) return;
    if (
      (msg.kind === "media" || msg.kind === "command") &&
      isValidSealedEnvelope(msg.envelope, expectedChannel)
    ) {
      const limit = msg.kind === "media" ? MAX_WS_MEDIA_BYTES : MAX_WS_COMMAND_BYTES;
      if (new TextEncoder().encode(message).byteLength > limit + WS_WRAPPER_HEADROOM_BYTES) {
        return;
      }
      const targetRole = msg.kind === "media" ? "mobile" : "desktop";
      await this.broadcast(msg.kind, msg.envelope, targetRole);
    }
  }

  async webSocketClose(ws, code, reason) {
    const safeCode =
      code === 1000 || (Number.isInteger(code) && code >= 3000 && code <= 4999)
        ? code
        : 1000;
    const safeReason = typeof reason === "string" ? reason.slice(0, 100) : "";
    try {
      ws.close(safeCode, safeReason);
    } catch {}
  }

  async webSocketError(ws) {
    try {
      ws.close(1011, "socket error");
    } catch {}
  }
}
