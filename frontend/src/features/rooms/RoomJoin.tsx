"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Badge, PageHeader } from "@/components/data";
import { Alert, Button, Panel, TextField } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { RoomPreview } from "@/lib/api/auction-types";
import { ApiError, apiFetch } from "@/lib/api/client";
import { MODE_INFO, codeError, normaliseCode } from "@/lib/rooms";

import { FranchiseBadge } from "../solo/franchise";

const asError = (err: unknown) => (err instanceof ApiError ? err : new ApiError(0, "UNKNOWN", "Something went wrong"));

export function RoomJoin() {
  const router = useRouter();
  const params = useSearchParams();
  const [code, setCode] = useState(() => params.get("code") ?? "");
  const [touched, setTouched] = useState(false);
  const [room, setRoom] = useState<RoomPreview | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [pending, setPending] = useState<"find" | "join" | null>(null);
  const invalid = codeError(code);

  async function find(raw = code) {
    if (pending || codeError(raw)) return setTouched(true);
    setPending("find");
    setError(null);
    try {
      const preview = await apiFetch<RoomPreview>("/auctions/rooms/lookup", {
        method: "POST",
        body: JSON.stringify({ join_code: normaliseCode(raw) }),
      });
      setRoom(preview);
      setPick((p) => (p && preview.seats.some((s) => s.franchise_code === p && !s.occupied_by) ? p : null));
    } catch (err) {
      setRoom(null);
      setError(asError(err));
    } finally {
      setPending(null);
    }
  }

  // A shared invite link carries the code; look the room up once on arrival.
  useEffect(() => {
    const shared = params.get("code");
    if (shared && !codeError(shared)) void find(shared);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function join() {
    if (pending || !room || !pick) return; // one join request at a time
    setPending("join");
    setError(null);
    try {
      await apiFetch(`/auctions/${room.auction_id}/join`, {
        method: "POST",
        body: JSON.stringify({ join_code: normaliseCode(code), franchise_code: pick }),
      });
      router.push(`/rooms/${room.auction_id}`);
    } catch (err) {
      const e = asError(err);
      setError(e);
      setPending(null);
      // Someone may have taken the seat or the room may have locked: show the current seats.
      if (["FRANCHISE_TAKEN", "HUMAN_SEATS_FULL", "AUCTION_LOCKED", "AUCTION_FULL"].includes(e.code)) void find();
    }
  }

  return (
    <div>
      <PageHeader eyebrow="Join a room" title={<>Enter the <span className="gold-text">room code</span></>}>
        Ask the host for the code shown in their lobby, then claim any open franchise.
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-[1fr_1.6fr]">
        <Panel>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void find();
            }}
            noValidate
          >
            <TextField
              label="Room code"
              value={code}
              autoComplete="off"
              autoCapitalize="characters"
              maxLength={20}
              onChange={(e) => {
                setCode(e.target.value);
                setRoom(null);
              }}
              onBlur={() => setTouched(true)}
              aria-invalid={touched && !!invalid}
            />
            {touched && invalid && <p className="mt-2 text-sm text-orange-200">{invalid}</p>}
            <Button type="submit" className="mt-4 w-full" pending={pending === "find"}>
              Find room
            </Button>
          </form>
          {error && (
            <div className="mt-4">
              <Alert>
                {error.code === "ROOM_NOT_FOUND" ? "No room matches that code. Check it with the host." : error.message}{" "}
                <span className="text-white/50">({error.code})</span>
              </Alert>
              {error.code === "ALREADY_SEATED" && room && (
                <Link href={`/rooms/${room.auction_id}`} className="mt-2 inline-block text-sm text-gold-300 underline">
                  Go to your room
                </Link>
              )}
            </div>
          )}
        </Panel>

        <Panel>
          {!room ? (
            <p className="text-white/55">The room and its open franchises appear here.</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">
                    {MODE_INFO[room.mode].title} · IPL {room.season_year}
                  </p>
                  <h2 className="font-display text-3xl uppercase tracking-wider">{room.name}</h2>
                </div>
                <Badge tone={room.joinable ? "pitch" : "ember"}>{room.joinable ? "Open" : "Closed"}</Badge>
              </div>
              <p className="mt-2 text-sm text-white/65">
                {room.humans} of {room.max_humans} human seats taken.{" "}
                {room.mode === "HYBRID" ? "Unclaimed franchises go to the AI when the host locks." : "Every seat is for a human."}
              </p>
              {!room.joinable && (
                <div className="mt-3">
                  <Alert tone="info">
                    {room.status === "CREATED" || room.status === "CONFIGURING"
                      ? "All human seats are taken."
                      : "This room has locked or started, so no one else can join."}
                  </Alert>
                </div>
              )}
              <ul aria-label="Choose a franchise" className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                {room.seats.map((s) => {
                  const taken = s.occupied_by !== null;
                  return (
                    <li key={s.franchise_code}>
                      <button
                        type="button"
                        disabled={taken || !room.joinable}
                        aria-pressed={pick === s.franchise_code}
                        onClick={() => setPick(s.franchise_code)}
                        className={clsx(
                          "w-full rounded-2xl border p-3 text-left transition",
                          pick === s.franchise_code ? "border-gold-400 bg-gold-400/10" : "border-white/10 bg-arena-950/40",
                          taken || !room.joinable ? "cursor-not-allowed opacity-45" : "hover:border-gold-400/60",
                        )}
                      >
                        <FranchiseBadge code={s.franchise_code} />
                        <p className="mt-2 text-sm font-semibold leading-tight">{s.franchise_name}</p>
                        <p className="text-xs text-white/55">{taken ? `Taken (${s.occupied_by === "AI" ? "AI" : "human"})` : "Open"}</p>
                      </button>
                    </li>
                  );
                })}
              </ul>
              <Button className="mt-5 w-full sm:w-auto" disabled={!pick || !room.joinable} pending={pending === "join"} onClick={join}>
                {pick ? `Join as ${pick}` : "Choose a franchise"}
              </Button>
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}
