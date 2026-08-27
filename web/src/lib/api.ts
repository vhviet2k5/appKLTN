/** Chat + trips/plans/expenses API. Chat streams SSE events; the rest is REST.
 * Mutations fall back to an offline outbox when the network is down. */

import { supabase } from "./supabase";
import type {
  ChatEvent,
  ExpenseRow,
  PlanRow,
  RoutePlan,
  TripDetail,
  TripRow,
} from "./types";
import {
  cacheDetail,
  cacheTrips,
  enqueueOffline,
  flushOutbox,
  loadOutbox,
  patchCachedTrip,
  removeOffline,
} from "./offline";

export const API_URL = (import.meta.env.VITE_API_URL as string) ?? "http://localhost:8000";

export interface ChatStreamHandlers {
  onSessionId: (id: string) => void;
  onEvent: (event: ChatEvent) => void;
  onDone: () => void;
  onError: (message: string) => void;
}

export async function authHeader(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token ?? "";
  return `Bearer ${token}`;
}

/** POST /api/chat and consume the SSE stream until [DONE]. */
export async function streamChat(
  message: string,
  sessionId: string | null,
  tripId: string | null,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: JSON.stringify({ message, session_id: sessionId || null, trip_id: tripId || null }),
      signal,
    });
  } catch {
    handlers.onError("Không thể kết nối tới máy chủ VietTravel.");
    return;
  }

  if (!response.ok || !response.body) {
    handlers.onError(response.status === 401 ? "Vui lòng đăng nhập lại." : `Lỗi máy chủ (${response.status}).`);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      for (const line of frame.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const payload = line.slice(6);
        if (payload === "[DONE]") {
          handlers.onDone();
          return;
        }
        try {
          const parsed = JSON.parse(payload);
          if (parsed.type === "session") handlers.onSessionId(parsed.session_id);
          else handlers.onEvent(parsed as ChatEvent);
        } catch {
          /* ignore malformed frame */
        }
      }
    }
  }
  handlers.onDone();
}

/** POST /api/chat/answer - reply to a pending ask_user question. */
export async function sendAnswer(sessionId: string, questionId: string, answer: string): Promise<boolean> {
  try {
    const resp = await fetch(`${API_URL}/api/chat/answer`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: await authHeader() },
      body: JSON.stringify({ session_id: sessionId, question_id: questionId, answer }),
    });
    return resp.ok;
  } catch {
    return false;
  }
}

export async function listPlans(): Promise<PlanRow[]> {
  const { data, error } = await supabase.from("plans").select("*").order("created_at", { ascending: false }).limit(50);
  if (error) throw error;
  return (data ?? []) as PlanRow[];
}

export async function listTrips(): Promise<TripRow[]> {
  const { data, error } = await supabase.from("trips").select("*").order("created_at", { ascending: false }).limit(50);
  if (error) throw error;
  return (data ?? []) as TripRow[];
}

export async function createTrip(input: {
  title: string;
  destination: string;
  start_date: string | null;
  end_date: string | null;
  budget?: number | null;
  notes?: string | null;
}): Promise<TripRow> {
  const { data, error } = await supabase.from("trips").insert(input).select().single();
  if (error) throw error;
  return data as TripRow;
}

// ------------------------------------------------------- REST (via FastAPI)

async function rest<T>(method: string, path: string, body?: unknown): Promise<T> {
  const resp = await fetch(`${API_URL}${path}`, {
    method,
    headers: { "Content-Type": "application/json", Authorization: await authHeader() },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!resp.ok) throw new Error(`API ${resp.status}`);
  return (await resp.json()) as T;
}

export async function fetchTrips(): Promise<TripRow[]> {
  const trips = await rest<TripRow[]>("GET", "/api/trips");
  cacheTrips(trips);
  return trips;
}

export async function fetchTripDetail(tripId: string): Promise<TripDetail> {
  const detail = await rest<TripDetail>("GET", `/api/trips/${tripId}`);
  cacheDetail(detail);
  return detail;
}

export async function apiCreateTrip(input: {
  title: string;
  destination?: string | null;
  status?: string;
  start_date?: string | null;
  end_date?: string | null;
  budget?: number | null;
  notes?: string | null;
}): Promise<TripRow> {
  try {
    return await rest<TripRow>("POST", "/api/trips", input);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({ label: `Create trip "${input.title}"`, method: "POST", path: "/trips", body: input });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiUpdateTrip(tripId: string, patch: Partial<TripRow>): Promise<TripRow> {
  try {
    const trip = await rest<TripRow>("PATCH", `/api/trips/${tripId}`, patch);
    patchCachedTrip(tripId, trip);
    return trip;
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({
        label: "Update trip",
        method: "PATCH",
        path: `/trips/${tripId}`,
        body: patch,
      });
      patchCachedTrip(tripId, patch);
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiDeleteTrip(tripId: string): Promise<void> {
  try {
    await rest<unknown>("DELETE", `/api/trips/${tripId}`);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({ label: "Delete trip", method: "DELETE", path: `/trips/${tripId}` });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiToggleFollow(trip: TripRow): Promise<TripRow> {
  return apiUpdateTrip(trip.id, { followed: !trip.followed });
}

export async function apiAddExpense(
  tripId: string,
  input: { location: string; description: string; amount: number; category: string; spent_at?: string | null }
): Promise<ExpenseRow> {
  try {
    return await rest<ExpenseRow>("POST", `/api/trips/${tripId}/expenses`, input);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({
        label: `Add cost ${input.amount} VND`,
        method: "POST",
        path: `/trips/${tripId}/expenses`,
        body: input,
      });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function apiDeleteExpense(expenseId: string): Promise<void> {
  try {
    await rest<unknown>("DELETE", `/api/expenses/${expenseId}`);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({ label: "Delete cost note", method: "DELETE", path: `/expenses/${expenseId}` });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

// -------------------------------------------------------- manual route plans

/** Body of PUT /api/trips/{id}/route-plan: the server owns id/user_id/trip_id. */
export type RoutePlanInput = Omit<RoutePlan, "id" | "user_id" | "trip_id">;

/** The route the user drew on /planner, or null if they have not yet. */
export async function fetchRoutePlan(tripId: string): Promise<RoutePlan | null> {
  return rest<RoutePlan | null>("GET", `/api/trips/${tripId}/route-plan`);
}

export async function saveRoutePlan(
  tripId: string,
  plan: RoutePlanInput
): Promise<RoutePlan> {
  try {
    return await rest<RoutePlan>("PUT", `/api/trips/${tripId}/route-plan`, plan);
  } catch (err) {
    if (!navigator.onLine) {
      enqueueOffline({
        label: `Lưu lộ trình (${plan.stops.length} điểm)`,
        method: "PUT",
        path: `/trips/${tripId}/route-plan`,
        body: plan,
      });
      throw new OfflineQueuedError();
    }
    throw err;
  }
}

export async function deleteRoutePlan(tripId: string): Promise<void> {
  await rest<unknown>("DELETE", `/api/trips/${tripId}/route-plan`);
}

export class OfflineQueuedError extends Error {
  constructor() {
    super("Saved offline - will sync when you are back online.");
    this.name = "OfflineQueuedError";
  }
}

export { flushOutbox, loadOutbox, removeOffline };
