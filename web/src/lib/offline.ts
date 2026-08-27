/** Offline support: localStorage cache + write outbox.
 *
 * Reads: cache-then-revalidate (instant hydrate, fresh fetch after).
 * Writes: if online -> straight through; if offline -> queued as replayable
 * request descriptors and flushed automatically on reconnect.
 */

import type { TripDetail, TripRow } from "./types";
import { supabase } from "./supabase";

const KEY_TRIPS = "vt_trips";
const KEY_DETAIL = (id: string) => `vt_detail_${id}`;
const KEY_OUTBOX = "vt_outbox";

const API_URL = (import.meta.env.VITE_API_URL as string) ?? "http://localhost:8000";

export interface OutboxEntry {
  key: string;
  label: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  body?: unknown;
}

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or unavailable */
  }
}

// ------------------------------------------------------------------- reads

export function cachedTrips(): TripRow[] {
  return read<TripRow[]>(KEY_TRIPS) ?? [];
}

export function cacheTrips(trips: TripRow[]): void {
  write(KEY_TRIPS, trips);
}

export function cachedDetail(tripId: string): TripDetail | null {
  return read<TripDetail>(KEY_DETAIL(tripId));
}

export function cacheDetail(detail: TripDetail): void {
  write(KEY_DETAIL(detail.trip.id), detail);
}

/** Apply an optimistic local change to the cached trip list. */
export function patchCachedTrip(tripId: string, patch: Partial<TripRow>): void {
  const trips = cachedTrips().map((t) => (t.id === tripId ? { ...t, ...patch } : t));
  cacheTrips(trips);
}

export function dropDetail(tripId: string): void {
  try {
    localStorage.removeItem(KEY_DETAIL(tripId));
  } catch {
    /* ignore */
  }
}

// ------------------------------------------------------------------ outbox

let flushing = false;

export function loadOutbox(): OutboxEntry[] {
  return read<OutboxEntry[]>(KEY_OUTBOX) ?? [];
}

export function saveOutbox(entries: OutboxEntry[]): void {
  write(KEY_OUTBOX, entries);
}

export function enqueueOffline(entry: Omit<OutboxEntry, "key">): OutboxEntry[] {
  const full: OutboxEntry = { ...entry, key: crypto.randomUUID() };
  const next = [...loadOutbox(), full];
  saveOutbox(next);
  return next;
}

export function removeOffline(key: string): OutboxEntry[] {
  const next = loadOutbox().filter((e) => e.key !== key);
  saveOutbox(next);
  return next;
}

async function bearer(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  return `Bearer ${data.session?.access_token ?? ""}`;
}

/** Replay all queued mutations; returns remaining count. */
export async function flushOutbox(): Promise<number> {
  let queue = loadOutbox();
  if (flushing || !queue.length || !navigator.onLine) return queue.length;
  flushing = true;
  for (const entry of queue) {
    try {
      const resp = await fetch(`${API_URL}/api${entry.path}`, {
        method: entry.method,
        headers: { "Content-Type": "application/json", Authorization: await bearer() },
        body: entry.body !== undefined ? JSON.stringify(entry.body) : undefined,
      });
      // 2xx/4xx -> done with it; only network/5xx keeps the entry.
      if (resp.status < 500) queue = removeOffline(entry.key);
    } catch {
      break; // still offline; retry on next online event
    }
  }
  flushing = false;
  return loadOutbox().length;
}

/** Call once at app start: wire auto-flush on reconnect. */
export function initOutbox(onChange?: () => void): void {
  window.addEventListener("online", () => {
    void flushOutbox().then(() => onChange?.());
  });
  if (navigator.onLine) void flushOutbox().then(() => onChange?.());
}

