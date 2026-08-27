import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Map, MapPin, MessageCircle, Plus, Star } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { TripMap } from "../components/map/TripMap";
import { ExpensesTab } from "../components/trips/ExpensesTab";
import { ExpenseModal, type ExpenseFormValues } from "../components/trips/ExpenseModal";
import { formatVnd } from "../components/trips/TripCard";
import { Button, Card, Spinner } from "../components/ui";
import { OfflineQueuedError, apiAddExpense, apiDeleteExpense, apiToggleFollow, fetchTripDetail } from "../lib/api";
import { cachedDetail } from "../lib/offline";
import type { ExpenseRow, TripDetail } from "../lib/types";

type Tab = "overview" | "itinerary" | "costs";

export function TripDetailPage() {
  const { tripId = "" } = useParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<TripDetail | null>(() => cachedDetail(tripId));
  const [tab, setTab] = useState<Tab>("overview");

  const refresh = useCallback(async () => {
    try {
      setDetail(await fetchTripDetail(tripId));
    } catch {
      /* offline: keep cache */
    }
  }, [tripId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  if (!detail) return <Spinner label="Loading trip..." />;
  const { trip } = detail;

  const handleFollow = async () => {
    try {
      await apiToggleFollow(trip);
      await refresh();
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) await refresh();
    }
  };

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-2 border-b border-blue-100 bg-white px-3 py-2.5">
        <button onClick={() => navigate("/trips")} aria-label="Back to trips" className="rounded-full p-2 text-gray-500 hover:bg-blue-50 hover:text-primary">
          <ArrowLeft className="size-5" />
        </button>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold text-primary-dark">{trip.title}</h1>
          <p className="flex items-center gap-1 text-xs text-gray-400">
            <MapPin className="size-3" /> {trip.destination ?? "TBD"} · {trip.status}
          </p>
        </div>
        <button
          onClick={() => void handleFollow()}
          aria-label={trip.followed ? "Unfollow" : "Follow"}
          className="rounded-full p-2 hover:bg-blue-50"
        >
          <Star className={`size-5 ${trip.followed ? "fill-amber-400 text-amber-400" : "text-gray-300"}`} />
        </button>
        <Button size="sm" variant="secondary" icon={<MessageCircle className="size-3.5" />} onClick={() => navigate(`/chat/${trip.id}`)}>
          Ask agent
        </Button>
      </header>

      <TabBar tab={tab} onChange={setTab} expenseCount={detail.expenses.length} />

      <main className="flex-1 overflow-y-auto px-4 py-4">
        {tab === "overview" && <OverviewTab detail={detail} onRefresh={refresh} />}
        {tab === "itinerary" && <ItineraryTab detail={detail} />}
        {tab === "costs" && (
          <CostsTabWrapper detail={detail} onRefresh={refresh} />
        )}
      </main>
    </div>
  );
}

function TabBar({ tab, onChange, expenseCount }: { tab: Tab; onChange: (t: Tab) => void; expenseCount: number }) {
  const tabs: { id: Tab; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "itinerary", label: "Itinerary" },
    { id: "costs", label: `Costs${expenseCount ? ` (${expenseCount})` : ""}` },
  ];
  return (
    <nav className="flex border-b border-blue-100 bg-white">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          className={`flex-1 py-2.5 text-xs font-medium ${
            tab === t.id ? "border-b-2 border-primary text-primary" : "text-gray-400 hover:text-gray-600"
          }`}
        >
          {t.label}
        </button>
      ))}
    </nav>
  );
}

function OverviewTab({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const { trip } = detail;
  return (
    <Card title="Trip info">
      <dl className="space-y-2 text-sm">
        <Row label="Destination" value={trip.destination ?? "TBD"} />
        <Row label="Dates" value={trip.start_date ? `${trip.start_date} → ${trip.end_date ?? "?"}` : "Not set"} />
        <Row label="Budget" value={trip.budget != null ? formatVnd(trip.budget) : "Not set"} />
        <Row label="Spent so far" value={formatVnd(detail.total_spent)} />
        <Row label="Status" value={trip.status} />
        <Row label="Notes" value={trip.notes || "-"} />
      </dl>
      <Button size="sm" variant="secondary" className="mt-4" onClick={() => void onRefresh()}>
        Refresh from server
      </Button>
    </Card>
  );
}

function ItineraryTab({ detail }: { detail: TripDetail }) {
  const navigate = useNavigate();
  const plan = detail.latest_plan;
  if (!plan)
    return (
      <Card>
        <p className="text-xs text-gray-400">No saved plan for this trip yet - ask the agent to build one in chat.</p>
        <Button
          size="sm"
          variant="secondary"
          className="mt-3"
          onClick={() => navigate(`/planner/${detail.trip.id}`)}
          icon={<Map className="size-3.5" />}
        >
          Plan it on the map
        </Button>
      </Card>
    );

  // Stops only carry coordinates when the agent passed them through, so the
  // map is opportunistic rather than guaranteed.
  const mapped = plan.days
    .flatMap((day) => day.stops)
    .filter((stop) => stop.lat !== null && stop.lon !== null)
    .map((stop) => ({ name: stop.name, lat: stop.lat as number, lon: stop.lon as number }));

  return (
    <div className="space-y-3">
      {mapped.length > 0 && (
        <Card>
          <TripMap points={mapped} />
          <Button
            size="sm"
            variant="secondary"
            className="mt-3"
            onClick={() => navigate(`/planner/${detail.trip.id}`)}
            icon={<Map className="size-3.5" />}
          >
            Open in map planner
          </Button>
        </Card>
      )}
      {plan.days.map((day) => (
        <Card key={day.date} title={`${day.date}${day.title ? ` · ${day.title}` : ""}`}>
          {day.notes && <p className="mb-2 text-xs text-gray-500">{day.notes}</p>}
          <ol className="space-y-1.5">
            {day.stops.map((stop) => (
              <li key={stop.name} className="flex items-start gap-2 text-sm">
                <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
                  {stop.order}
                </span>
                <span>
                  <span className="font-medium text-gray-900">{stop.name}</span>
                  <span className="ml-1 text-xs text-gray-400">~{stop.suggested_duration_hours}h</span>
                  {stop.description && <p className="text-xs text-gray-500">{stop.description}</p>}
                </span>
              </li>
            ))}
          </ol>
        </Card>
      ))}
      {plan.tips.length > 0 && (
        <Card title="Tips">
          <ul className="list-inside list-disc space-y-1 text-xs text-gray-600">
            {plan.tips.map((tip, i) => (
              <li key={i}>{tip}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function CostsTabWrapper({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const [modalOpen, setModalOpen] = useState(false);

  const submitExpense = async (values: ExpenseFormValues) => {
    await apiAddExpense(detail.trip.id, {
      location: values.location.trim(),
      description: values.description.trim(),
      amount: Number(values.amount),
      category: values.category,
      spent_at: values.spent_at || null,
    });
    await onRefresh();
  };

  const deleteExpense = async (expense: ExpenseRow) => {
    try {
      await apiDeleteExpense(expense.id);
      await onRefresh();
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) await onRefresh();
    }
  };

  return (
    <>
      <ExpensesTab
        expenses={detail.expenses}
        totalsByLocation={detail.totals_by_location}
        totalSpent={detail.total_spent}
        budget={detail.trip.budget}
        pendingOffline={0}
        onAdd={() => setModalOpen(true)}
        onDelete={(e) => void deleteExpense(e)}
      />
      <button
        aria-label="Add cost note"
        onClick={() => setModalOpen(true)}
        className="absolute bottom-20 right-5 z-10 rounded-full bg-primary p-4 text-white shadow-lg shadow-primary/30 active:scale-95"
      >
        <Plus className="size-6" />
      </button>
      <ExpenseModal open={modalOpen} tripId={detail.trip.id} knownLocations={Object.keys(detail.totals_by_location)} onClose={() => setModalOpen(false)} onSubmit={submitExpense} />
    </>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="shrink-0 text-gray-500">{label}</dt>
      <dd className="text-right font-medium text-gray-900">{value}</dd>
    </div>
  );
}
