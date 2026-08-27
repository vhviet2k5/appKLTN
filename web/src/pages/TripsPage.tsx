import { useCallback, useEffect, useState } from "react";
import { Plus, RefreshCcw } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import { TripCard } from "../components/trips/TripCard";
import { TripFormModal, type TripFormValues } from "../components/trips/TripFormModal";
import { Button, Card, Spinner } from "../components/ui";
import {
  OfflineQueuedError,
  apiCreateTrip,
  apiDeleteTrip,
  apiToggleFollow,
  apiUpdateTrip,
  fetchTrips,
} from "../lib/api";
import { cachedTrips } from "../lib/offline";
import type { TripRow } from "../lib/types";

export function TripsPage() {
  const [trips, setTrips] = useState<TripRow[]>(() => cachedTrips());
  const [loading, setLoading] = useState(true);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<TripRow | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setTrips(await fetchTrips());
    } catch {
      /* offline: keep cache */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const withBusy = async (id: string, run: () => Promise<unknown>) => {
    setBusyId(id);
    try {
      await run();
      await refresh();
      return true;
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) {
        patchLocal(id);
        return true;
      }
      return false;
    } finally {
      setBusyId(null);
    }
  };

  const patchLocal = (id: string) =>
    setTrips((ts) => ts.map((t) => (t.id === id ? { ...t, followed: !t.followed } : t)));

  const handleFollow = (trip: TripRow) => void withBusy(trip.id, () => apiToggleFollow(trip));

  const handleDelete = (trip: TripRow) => {
    if (!window.confirm(`Delete "${trip.title}"? This also removes its plans and cost notes.`)) return;
    void withBusy(trip.id, () => apiDeleteTrip(trip.id));
  };

  const handleSubmit = async (values: TripFormValues) => {
    if (editing) {
      await apiUpdateTrip(editing.id, toPatch(values));
    } else {
      await apiCreateTrip({ ...toPatch(values), title: values.title });
    }
  };

  return (
    <div className="flex h-full flex-col">
      <AppBar title="My trips" />
      <main className="flex-1 overflow-y-auto px-4 py-4">
        <div className="mb-3 flex items-center justify-between">
          <Button size="sm" icon={<Plus className="size-3.5" />} onClick={() => { setEditing(null); setFormOpen(true); }}>
            New trip
          </Button>
          <Button size="sm" variant="ghost" icon={<RefreshCcw className="size-3.5" />} onClick={() => void refresh()}>
            Refresh
          </Button>
        </div>
        {loading && trips.length === 0 ? (
          <Spinner label="Loading trips..." />
        ) : trips.length === 0 ? (
          <Card>
            <p className="text-sm font-medium text-gray-700">No trips yet</p>
            <p className="mt-1 text-xs text-gray-500">Create one manually or just tell the agent in chat - it can manage everything for you.</p>
          </Card>
        ) : (
          <div className="space-y-2.5">
            {trips.map((trip) => (
              <TripCard
                key={trip.id}
                trip={trip}
                busy={busyId === trip.id}
                onToggleFollow={handleFollow}
                onEdit={(t) => { setEditing(t); setFormOpen(true); }}
                onDelete={handleDelete}
              />
            ))}
          </div>
        )}
      </main>
      <TripFormModal
        open={formOpen}
        trip={editing}
        onClose={() => setFormOpen(false)}
        onSubmit={handleSubmit}
      />
      <BottomNav />
    </div>
  );
}

function toPatch(values: TripFormValues): Partial<TripRow> & { title?: string } {
  return {
    ...(values.title.trim() ? { title: values.title.trim() } : {}),
    destination: values.destination.trim() || null,
    status: values.status,
    start_date: values.start_date || null,
    end_date: values.end_date || null,
    budget: values.budget ? Number(values.budget) : null,
    notes: values.notes.trim() || null,
  };
}
