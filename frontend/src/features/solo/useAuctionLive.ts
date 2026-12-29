"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { Snapshot } from "@/lib/api/auction-types";
import { ApiError, apiFetch } from "@/lib/api/client";
import { EMPTY, acceptRest, apply } from "@/lib/solo";
import type { Incoming, LiveState } from "@/lib/solo";

export type Connection = "connecting" | "live" | "reconnecting" | "offline";

const PING_MS = 20_000;
const MAX_BACKOFF_MS = 10_000;

/**
 * Live auction state over the existing WebSocket, reached through the Next.js /api/v1 proxy.
 * Each connection uses a fresh single-use ticket. The server sends a full snapshot first, so
 * every reconnect starts from authoritative state; ordered events are then applied and any
 * gap or partial event asks the server for a resync over the same socket. No polling.
 */
export function useAuctionLive(auctionId: string) {
  const [live, setLive] = useState<LiveState>(EMPTY);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [error, setError] = useState<ApiError | null>(null);
  const liveRef = useRef(live);
  const socketRef = useRef<WebSocket | null>(null);

  const replace = useCallback((next: LiveState) => {
    liveRef.current = next;
    setLive(next);
  }, []);

  /** Adopt a REST response (for example after a host action) without moving backwards. */
  const adopt = useCallback((snap: Snapshot) => replace(acceptRest(liveRef.current, snap)), [replace]);

  useEffect(() => {
    let stopped = false;
    let attempt = 0;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;

    const send = (ws: WebSocket, body: object) => {
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(body));
    };

    async function connect() {
      if (stopped) return;
      setConnection(attempt === 0 ? "connecting" : "reconnecting");
      let url: string;
      try {
        const t = await apiFetch<{ ticket: string; url: string }>(
          `/auctions/${encodeURIComponent(auctionId)}/ws-ticket`,
          { method: "POST" },
        );
        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        url = `${proto}//${window.location.host}${t.url}?ticket=${encodeURIComponent(t.ticket)}`;
      } catch (err) {
        if (err instanceof ApiError && (err.status === 404 || err.status === 403)) {
          setError(err);
          setConnection("offline");
          return; // not a member: never retry
        }
        schedule();
        return;
      }
      const ws = new WebSocket(url);
      socketRef.current = ws;
      ws.onopen = () => {
        attempt = 0;
        setConnection("live");
        ping = setInterval(() => send(ws, { type: "ping" }), PING_MS);
      };
      ws.onmessage = (raw) => {
        let msg: Incoming;
        try {
          msg = JSON.parse(String(raw.data)) as Incoming;
        } catch {
          return;
        }
        const { state, resync } = apply(liveRef.current, msg);
        if (state !== liveRef.current) replace(state);
        if (resync === "after") send(ws, { type: "resync", after: liveRef.current.sequence });
        if (resync === "full") send(ws, { type: "resync" });
      };
      ws.onclose = (ev) => {
        clearInterval(ping);
        if (socketRef.current === ws) socketRef.current = null;
        if (stopped) return;
        if (ev.code === 4403) {
          setConnection("offline");
          setError(new ApiError(403, "ORIGIN_REJECTED", "This page's origin is not trusted by the server"));
          return;
        }
        schedule();
      };
    }

    function schedule() {
      if (stopped) return;
      setConnection("reconnecting");
      const delay = Math.min(MAX_BACKOFF_MS, 1000 * 2 ** attempt);
      attempt += 1;
      retry = setTimeout(connect, delay);
    }

    // REST first so the page renders even before the socket is up.
    apiFetch<Snapshot>(`/auctions/${encodeURIComponent(auctionId)}/state`)
      .then((snap) => !stopped && adopt(snap))
      .catch((err: unknown) => {
        if (!stopped && err instanceof ApiError) setError(err);
      });
    connect();

    const reconnectNow = () => {
      if (!socketRef.current && !stopped) {
        clearTimeout(retry);
        attempt = 0;
        connect();
      }
    };
    window.addEventListener("online", reconnectNow);
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearInterval(ping);
      window.removeEventListener("online", reconnectNow);
      socketRef.current?.close();
    };
  }, [auctionId, adopt, replace]);

  return { ...live, connection, error, adopt };
}
