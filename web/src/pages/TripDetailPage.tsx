import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Map, MapPin, MessageCircle, Plus, Star } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { TripMap } from "../components/map/TripMap";
import { ExpensesTab } from "../components/trips/ExpensesTab";
import { ExpenseModal, type ExpenseFormValues } from "../components/trips/ExpenseModal";
import { formatVnd } from "../components/trips/TripCard";
import { Button, Card, Modal, Spinner } from "../components/ui";
import {
  ApiError,
  OfflineQueuedError,
  apiAddExpense,
  apiDeleteExpense,
  apiToggleFollow,
  apiUpdateExpense,
  fetchRoutePlan,
  fetchTripDetail,
} from "../lib/api";
import { statusLabel } from "../lib/labels";
import { cachedDetail } from "../lib/offline";
import type { ExpenseRow, RoutePlan, TripDetail } from "../lib/types";

type Tab = "overview" | "itinerary" | "costs";
type LoadState = "loading" | "ready" | "missing" | "error";

export function TripDetailPage() {
  const { tripId = "" } = useParams();
  const navigate = useNavigate();
  const [tab, setTab] = useState<Tab>("overview");
  const [detail, setDetail] = useState<TripDetail | null>(() => cachedDetail(tripId));
  // "missing" = the server confirmed the trip does not exist; "error" = we
  // could not load it AND have no cache to show instead.
  const [state, setState] = useState<LoadState>(() => (cachedDetail(tripId) ? "ready" : "loading"));
  const requestIdRef = useRef(0);

  const refresh = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    try {
      const fresh = await fetchTripDetail(tripId);
      if (requestId !== requestIdRef.current) return;
      setDetail(fresh);
      setState("ready");
    } catch (exc) {
      if (requestId !== requestIdRef.current) return;
      if (exc instanceof ApiError && exc.status === 404) {
        setState("missing");
        return;
      }
      // Transient failure: keep any cached view; only show an error screen
      // when there is nothing to show at all.
      setState((prev) => (prev === "ready" ? prev : "error"));
    }
  }, [tripId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  if (state === "missing") {
    return (
      <FullMessage
        title="Không tìm thấy chuyến đi"
        text="Chuyến đi có thể đã bị xóa, hoặc liên kết không đúng."
        action={<Button onClick={() => navigate("/trips")}>Xem danh sách chuyến đi</Button>}
      />
    );
  }
  if (state === "error") {
    return (
      <FullMessage
        title="Không thể tải chuyến đi"
        text="Không kết nối được máy chủ. Hãy kiểm tra mạng rồi thử lại."
        action={<Button onClick={() => void refresh()}>Thử lại</Button>}
      />
    );
  }
  if (!detail) return <Spinner label="Đang tải chuyến đi..." />;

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
        <button onClick={() => navigate("/trips")} aria-label="Quay lại danh sách chuyến đi" className="rounded-full p-2 text-gray-500 hover:bg-blue-50 hover:text-primary">
          <ArrowLeft className="size-5" />
        </button>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-sm font-semibold text-primary-dark">{trip.title}</h1>
          <p className="flex items-center gap-1 text-xs text-gray-500">
            <MapPin className="size-3" /> {trip.destination ?? "Chưa rõ điểm đến"} · {statusLabel(trip.status)}
          </p>
        </div>
        <button
          onClick={() => void handleFollow()}
          aria-label={trip.followed ? "Bỏ theo dõi chuyến đi" : "Theo dõi chuyến đi"}
          className="rounded-full p-2 hover:bg-blue-50"
        >
          <Star className={`size-5 ${trip.followed ? "fill-amber-400 text-amber-400" : "text-gray-300"}`} />
        </button>
        <Button size="sm" variant="secondary" icon={<MessageCircle className="size-3.5" />} onClick={() => navigate(`/chat/${trip.id}`)}>
          Hỏi trợ lý
        </Button>
      </header>

      <TabBar tab={tab} onChange={setTab} expenseCount={detail.expenses.length} />

      <main className="flex-1 overflow-y-auto px-4 py-4">
        {tab === "overview" && <OverviewTab detail={detail} onRefresh={refresh} />}
        {tab === "itinerary" && <ItineraryTab detail={detail} />}
        {tab === "costs" && <CostsTabWrapper detail={detail} onRefresh={refresh} />}
      </main>
    </div>
  );
}

function FullMessage({ title, text, action }: { title: string; text: string; action: React.ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
      <h1 className="text-lg font-bold text-primary-dark">{title}</h1>
      <p className="max-w-xs text-sm text-gray-500">{text}</p>
      {action}
    </div>
  );
}

function TabBar({ tab, onChange, expenseCount }: { tab: Tab; onChange: (t: Tab) => void; expenseCount: number }) {
  const tabs: { id: Tab; label: string }[] = [
    { id: "overview", label: "Tổng quan" },
    { id: "itinerary", label: "Lịch trình" },
    { id: "costs", label: `Chi phí${expenseCount ? ` (${expenseCount})` : ""}` },
  ];
  return (
    <nav className="flex border-b border-blue-100 bg-white">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          aria-current={tab === t.id ? "page" : undefined}
          className={`flex-1 py-2.5 text-xs font-medium ${
            tab === t.id ? "border-b-2 border-primary text-primary" : "text-gray-500 hover:text-gray-700"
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
    <Card title="Thông tin chuyến đi">
      <dl className="space-y-2 text-sm">
        <Row label="Điểm đến" value={trip.destination ?? "Chưa rõ"} />
        <Row label="Thời gian" value={trip.start_date ? `${trip.start_date} → ${trip.end_date ?? "?"}` : "Chưa chọn"} />
        <Row label="Ngân sách" value={trip.budget != null ? formatVnd(trip.budget) : "Chưa đặt"} />
        <Row label="Đã chi" value={formatVnd(detail.total_spent)} />
        <Row label="Trạng thái" value={statusLabel(trip.status)} />
        <Row label="Ghi chú" value={trip.notes || "-"} />
      </dl>
      <Button size="sm" variant="secondary" className="mt-4" onClick={() => void onRefresh()}>
        Làm mới từ máy chủ
      </Button>
    </Card>
  );
}

function ItineraryTab({ detail }: { detail: TripDetail }) {
  const navigate = useNavigate();
  const [routePlan, setRoutePlan] = useState<RoutePlan | null | "loading">("loading");

  useEffect(() => {
    let cancelled = false;
    fetchRoutePlan(detail.trip.id)
      .then((rp) => {
        if (!cancelled) setRoutePlan(rp);
      })
      .catch(() => {
        if (!cancelled) setRoutePlan(null);
      });
    return () => {
      cancelled = true;
    };
  }, [detail.trip.id]);

  if (routePlan === "loading") return <Spinner label="Đang tải lịch trình..." />;

  const chatPlan = detail.latest_plan;
  if (!chatPlan && !routePlan) {
    return (
      <Card>
        <p className="text-xs text-gray-500">
          Chưa có lịch trình nào cho chuyến đi này. Hãy nhờ trợ lý lập lịch trong khung chat, hoặc tự vẽ
          lộ trình trên bản đồ.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="secondary"
            icon={<MessageCircle className="size-3.5" />}
            onClick={() => navigate(`/chat/${detail.trip.id}`)}
          >
            Hỏi trợ lý
          </Button>
          <Button
            size="sm"
            variant="secondary"
            icon={<Map className="size-3.5" />}
            onClick={() => navigate(`/planner/${detail.trip.id}`)}
          >
            Lên kế hoạch trên bản đồ
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-3">
      {routePlan && <RoutePlanCard plan={routePlan} tripId={detail.trip.id} />}
      {chatPlan && (
        <>
          {routePlan && (
            <h3 className="pt-1 text-xs font-semibold uppercase tracking-wide text-gray-400">
              Lịch trình chi tiết từ trợ lý
            </h3>
          )}
          <ChatPlanCard plan={chatPlan} tripId={detail.trip.id} />
        </>
      )}
    </div>
  );
}

/** The route the user drew on the Map planner. */
function RoutePlanCard({ plan, tripId }: { plan: RoutePlan; tripId: string }) {
  const navigate = useNavigate();
  const points = [plan.origin, plan.destination, ...plan.stops]
    .filter((p): p is NonNullable<typeof p> => p !== null)
    .map((p) => ({ name: p.name, lat: p.lat, lon: p.lon }));

  return (
    <Card title="Lộ trình trên bản đồ">
      <p className="text-sm text-gray-800">
        <span className="font-medium">{plan.origin?.name ?? "Chưa rõ điểm đi"}</span>
        <span className="mx-1.5 text-gray-400">→</span>
        <span className="font-medium">{plan.destination?.name ?? "Chưa rõ điểm đến"}</span>
      </p>
      {plan.total_distance_km != null && (
        <p className="mt-0.5 text-xs text-gray-500">
          {Math.round(plan.total_distance_km)} km
          {plan.total_duration_min != null
            ? ` · ~${formatDuration(plan.total_duration_min)}`
            : ""}
          {plan.geometry_source === "straight_line" ? " · ước lượng đường thẳng" : ""}
        </p>
      )}
      {plan.stops.length > 0 && (
        <ol className="mt-2 space-y-1.5">
          {plan.stops.map((stop, i) => (
            <li key={stop.id} className="flex items-start gap-2 text-sm">
              <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
                {i + 1}
              </span>
              <span className="font-medium text-gray-900">{stop.name}</span>
            </li>
          ))}
        </ol>
      )}
      {points.length >= 2 && (
        <div className="mt-3">
          <TripMap points={points} />
        </div>
      )}
      <Button
        size="sm"
        variant="secondary"
        className="mt-3"
        onClick={() => navigate(`/planner/${tripId}`)}
        icon={<Map className="size-3.5" />}
      >
        Mở trong trình lập kế hoạch
      </Button>
    </Card>
  );
}

function ChatPlanCard({ plan, tripId }: { plan: NonNullable<TripDetail["latest_plan"]>; tripId: string }) {
  const navigate = useNavigate();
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
            onClick={() => navigate(`/planner/${tripId}`)}
            icon={<Map className="size-3.5" />}
          >
            Mở trong trình lập kế hoạch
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
                  <span className="ml-1 text-xs text-gray-500">~{stop.suggested_duration_hours} giờ</span>
                  {stop.description && <p className="text-xs text-gray-500">{stop.description}</p>}
                </span>
              </li>
            ))}
          </ol>
        </Card>
      ))}
      {plan.tips.length > 0 && (
        <Card title="Mẹo hay">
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

function formatDuration(minutes: number): string {
  const rounded = Math.round(minutes);
  if (rounded < 60) return `${rounded} phút`;
  return `${Math.floor(rounded / 60)} giờ ${rounded % 60} phút`;
}

function CostsTabWrapper({ detail, onRefresh }: { detail: TripDetail; onRefresh: () => Promise<void> }) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ExpenseRow | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ExpenseRow | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const submitExpense = async (values: ExpenseFormValues) => {
    const payload = {
      location: values.location.trim(),
      description: values.description.trim(),
      amount: Number(values.amount),
      category: values.category,
      spent_at: values.spent_at || null,
    };
    if (editing) await apiUpdateExpense(editing.id, payload);
    else await apiAddExpense(detail.trip.id, payload);
    await onRefresh();
  };

  const confirmDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await apiDeleteExpense(pendingDelete.id);
      await onRefresh();
      setPendingDelete(null);
    } catch (exc) {
      if (exc instanceof OfflineQueuedError) {
        await onRefresh();
        setPendingDelete(null);
      } else {
        setDeleteError(exc instanceof Error ? exc.message : "Không xóa được ghi chú chi phí.");
      }
    } finally {
      setDeleting(false);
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
        onAdd={() => {
          setEditing(null);
          setModalOpen(true);
        }}
        onEdit={(expense) => {
          setEditing(expense);
          setModalOpen(true);
        }}
        onDelete={setPendingDelete}
      />
      <button
        aria-label="Thêm ghi chú chi phí"
        onClick={() => {
          setEditing(null);
          setModalOpen(true);
        }}
        className="absolute bottom-20 right-5 z-10 rounded-full bg-primary p-4 text-white shadow-lg shadow-primary/30 active:scale-95"
      >
        <Plus className="size-6" />
      </button>
      <ExpenseModal
        open={modalOpen}
        tripId={detail.trip.id}
        expense={editing}
        knownLocations={Object.keys(detail.totals_by_location)}
        onClose={() => {
          setModalOpen(false);
          setEditing(null);
        }}
        onSubmit={submitExpense}
      />
      <Modal
        open={pendingDelete !== null}
        title="Xóa ghi chú chi phí?"
        onClose={() => {
          if (!deleting) setPendingDelete(null);
        }}
      >
        {pendingDelete && (
          <p className="text-sm text-gray-600">
            Ghi chú “{pendingDelete.description || pendingDelete.category}” (
            {formatVnd(pendingDelete.amount)}) sẽ bị xóa vĩnh viễn.
          </p>
        )}
        {deleteError && (
          <p role="alert" className="mt-2 text-xs font-medium text-red-600">
            {deleteError}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPendingDelete(null)} disabled={deleting}>
            Để nguyên
          </Button>
          <Button variant="danger" loading={deleting} onClick={() => void confirmDelete()}>
            Xóa
          </Button>
        </div>
      </Modal>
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
