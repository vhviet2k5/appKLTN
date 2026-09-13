/** Offline support: localStorage cache + write outbox.
 *
 * Reads: cache-then-revalidate (instant hydrate, fresh fetch after).
 * Writes: if online -> straight through; if offline -> queued as replayable
 * request descriptors and flushed automatically on reconnect.
 */

import type { TripDetail, TripRow } from "./types";
import { getToken } from "./auth";
import { API_URL } from "./config";

const KEY_TRIPS = "vt_trips";
const KEY_DETAIL = (id: string) => `vt_detail_${id}`;
const KEY_OUTBOX = "vt_outbox";

export interface OutboxEntry {
  key: string;
  label: string;
  method: "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  body?: unknown;
  /** Times the server rejected this write (4xx). The entry is only given up
   *  on after several failures — never dropped on the first bad response. */
  attempts?: number;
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

function bearer(): string {
  return `Bearer ${getToken()}`;
}

/** A 4xx-rejected entry is retried on this many flush cycles before being
 *  given up on. (A 401 never drops anything — the session is just expired.) */
const MAX_ATTEMPTS = 5;

/** Replay all queued mutations; returns remaining count. */
export async function flushOutbox(): Promise<number> {
  const queue = loadOutbox();
  if (flushing || !queue.length || !navigator.onLine) return queue.length;
  flushing = true;
  for (const entry of queue) {
    try {
      const resp = await fetch(`${API_URL}/api${entry.path}`, {
        method: entry.method,
        headers: { "Content-Type": "application/json", Authorization: bearer() },
        body: entry.body !== undefined ? JSON.stringify(entry.body) : undefined,
      });
      if (resp.status === 401) break; // session expired: keep every entry
      if (resp.status < 300) {
        removeOffline(entry.key);
        continue;
      }
      if (resp.status < 500) {
        // The server refused the write. Never silently delete user data on
        // the first rejection: keep the entry for later flushes and only
        // give up on it after MAX_ATTEMPTS.
        const attempts = (entry.attempts ?? 0) + 1;
        if (attempts >= MAX_ATTEMPTS) {
          removeOffline(entry.key);
        } else {
          saveOutbox(
            loadOutbox().map((e) => (e.key === entry.key ? { ...e, attempts } : e))
          );
        }
        continue;
      }
      break; // 5xx: server trouble; retry on the next flush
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

