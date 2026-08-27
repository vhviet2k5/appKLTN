import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowRight, Flag, MapPin, RefreshCw } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import {
  FitBounds,
  MapClickHandler,
  MapView,
  VIETNAM_CENTER,
  VIETNAM_ZOOM,
} from "../components/map/MapView";
import { EndpointMarker, PlaceMarkers } from "../components/map/PlaceMarkers";
import { RouteLine } from "../components/map/RouteLine";
import { CorridorSlider } from "../components/planner/CorridorSlider";
import { DestinationSearch } from "../components/planner/DestinationSearch";
import { OriginPrompt } from "../components/planner/OriginPrompt";
import { PlannerSummary } from "../components/planner/PlannerSummary";
import { StopList } from "../components/planner/StopList";
import { Button, Spinner } from "../components/ui";
import { useGeolocation } from "../hooks/useGeolocation";
import { useOfflinePlaces } from "../hooks/useOfflinePlaces";
import { OfflineQueuedError, apiCreateTrip, fetchRoutePlan, saveRoutePlan } from "../lib/api";
import { boundsOf, placesWithinCorridor, type CorridorPlace } from "../lib/geo";
import type { SearchHit } from "../lib/placesDb";
import { MAX_ROUTE_STOPS, fetchRoute, type RoutePoint } from "../lib/routing";
import type { GeometrySource, LatLon, RouteStopRef } from "../lib/types";

const DRAFT_KEY = "vt_route_plan_draft";
/** Rapid marker taps would otherwise fire one routing request each. */
const ROUTE_DEBOUNCE_MS = 400;

type SheetTarget = "origin" | "destination" | null;

interface Endpoint {
  id: string;
  name: string;
  lat: number;
  lon: number;
}

interface DraftState {
  origin: Endpoint | null;
  destination: Endpoint | null;
  stops: RouteStopRef[];
  corridorKm: number;
  optimizeOrder: boolean;
}

const EMPTY_DRAFT: DraftState = {
  origin: null,
  destination: null,
  stops: [],
  corridorKm: 15,
  optimizeOrder: false,
};

function readDraft(): DraftState {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    return raw ? { ...EMPTY_DRAFT, ...(JSON.parse(raw) as DraftState) } : EMPTY_DRAFT;
  } catch {
    return EMPTY_DRAFT;
  }
}

function toEndpoint(ref: RouteStopRef | null): Endpoint | null {
  return ref ? { id: ref.id, name: ref.name, lat: ref.lat, lon: ref.lon } : null;
}

function hitToEndpoint(hit: SearchHit): Endpoint {
  return { id: hit.id, name: hit.name, lat: hit.lat, lon: hit.lon };
}

/** Manual trip planner: pick an origin and a destination, see the road drawn
 *  between them with catalog places along the corridor, and toggle stops on
 *  and off to reshape the route. */
export function PlannerPage() {
  const { tripId } = useParams<{ tripId?: string }>();
  const navigate = useNavigate();
  const geo = useGeolocation();
  const catalog = useOfflinePlaces();

  // Opening a specific trip must not inherit an unrelated draft from the Map
  // tab; the saved plan is fetched below.
  const [draft, setDraft] = useState<DraftState>(() => (tripId ? EMPTY_DRAFT : readDraft()));
  const [sheet, setSheet] = useState<SheetTarget>(null);
  const [pinMode, setPinMode] = useState(false);
  const [geometry, setGeometry] = useState<LatLon[]>([]);
  const [geometrySource, setGeometrySource] = useState<GeometrySource>("osrm");
  const [distanceKm, setDistanceKm] = useState<number | null>(null);
  const [durationMin, setDurationMin] = useState<number | null>(null);
  const [routing, setRouting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const { origin, destination, stops, corridorKm, optimizeOrder } = draft;
  const patch = useCallback(
    (next: Partial<DraftState>) => setDraft((d) => ({ ...d, ...next })),
    []
  );

  // ------------------------------------------------------------ persistence

  // Load an existing saved plan when opened for a trip; otherwise the draft
  // from localStorage is already in state.
  useEffect(() => {
    if (!tripId) return;
    let cancelled = false;
    void fetchRoutePlan(tripId)
      .then((plan) => {
        if (cancelled || !plan) return;
        setDraft({
          origin: toEndpoint(plan.origin),
          destination: toEndpoint(plan.destination),
          stops: plan.stops,
          corridorKm: plan.corridor_km,
          optimizeOrder: plan.optimize_order,
        });
      })
      .catch(() => {
        // No saved plan, or offline: fall through to whatever the draft holds.
      });
    return () => {
      cancelled = true;
    };
  }, [tripId]);

  useEffect(() => {
    if (tripId) return; // saved plans persist server-side, not as a draft
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } catch {
      /* storage full or unavailable */
    }
  }, [draft, tripId]);

  // ----------------------------------------------------------------- routing

  const routePoints = useMemo<RoutePoint[]>(() => {
    const points: RoutePoint[] = [];
    if (origin) points.push({ name: origin.name, lat: origin.lat, lon: origin.lon });
    points.push(...stops.map((s) => ({ name: s.name, lat: s.lat, lon: s.lon })));
    if (destination) {
      points.push({ name: destination.name, lat: destination.lat, lon: destination.lon });
    }
    return points;
  }, [origin, destination, stops]);

  // Re-drive the route whenever the selection changes, debounced so a burst of
  // marker taps issues one request.
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    if (routePoints.length < 2) {
      setGeometry([]);
      setDistanceKm(null);
      setDurationMin(null);
      return;
    }

    const timer = setTimeout(() => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setRouting(true);

      void fetchRoute(routePoints, optimizeOrder, controller.signal)
        .then((result) => {
          setGeometry(result.geometry);
          setGeometrySource(result.geometry_source);
          setDistanceKm(result.total_distance_km);
          setDurationMin(result.total_duration_min);
          // With optimisation on, OSRM decides the visiting order; mirror it
          // back into the list so the numbers on the map match the sidebar.
          if (optimizeOrder && result.order_optimized) {
            setDraft((d) => {
              const next = reorderStops(d.stops, result.stops);
              // Same reference means nothing moved; returning `d` unchanged
              // avoids a render (and a re-route) on every recalculation.
              return next === d.stops ? d : { ...d, stops: next };
            });
          }
        })
        .catch((err) => {
          if (!(err instanceof DOMException && err.name === "AbortError")) {
            setNotice("Không tính được lộ trình.");
          }
        })
        .finally(() => setRouting(false));
    }, ROUTE_DEBOUNCE_MS);

    return () => clearTimeout(timer);
  }, [routePoints, optimizeOrder]);

  // --------------------------------------------------------------- corridor

  const candidates = useMemo<CorridorPlace[]>(() => {
    if (geometry.length < 2 || !catalog.ready) return [];
    return placesWithinCorridor(geometry, catalog.places, corridorKm, 120);
  }, [geometry, catalog.places, catalog.ready, corridorKm]);

  const selectedIds = useMemo(() => new Set(stops.map((s) => s.id)), [stops]);
  const orderById = useMemo(
    () => new Map(stops.map((s, i) => [s.id, i])),
    [stops]
  );

  /** Stops in the order they are met along the road, so a place added last
   *  does not land at the end of a route it sits in the middle of. */
  const insertInRouteOrder = useCallback(
    (place: CorridorPlace): RouteStopRef[] => {
      const progressById = new Map(candidates.map((c) => [c.id, c.route_progress]));
      const next: RouteStopRef[] = [
        ...stops,
        {
          id: place.id,
          name: place.name,
          lat: place.lat,
          lon: place.lon,
          kind: place.kind,
          province: catalog.provinceById.get(place.province_id)?.name ?? "",
          order: 0,
        },
      ];
      next.sort((a, b) => (progressById.get(a.id) ?? 1) - (progressById.get(b.id) ?? 1));
      return next.map((s, i) => ({ ...s, order: i }));
    },
    [stops, candidates, catalog.provinceById]
  );

  const toggleStop = useCallback(
    (place: CorridorPlace) => {
      if (selectedIds.has(place.id)) {
        patch({ stops: stops.filter((s) => s.id !== place.id).map((s, i) => ({ ...s, order: i })) });
        return;
      }
      if (stops.length + 2 >= MAX_ROUTE_STOPS) {
        setNotice(`Tối đa ${MAX_ROUTE_STOPS - 2} điểm dừng cho một tuyến.`);
        return;
      }
      patch({ stops: insertInRouteOrder(place) });
    },
    [selectedIds, stops, patch, insertInRouteOrder]
  );

  const moveStop = useCallback(
    (id: string, direction: -1 | 1) => {
      const index = stops.findIndex((s) => s.id === id);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= stops.length) return;
      const next = [...stops];
      [next[index], next[target]] = [next[target], next[index]];
      patch({ stops: next.map((s, i) => ({ ...s, order: i })) });
    },
    [stops, patch]
  );

  // ----------------------------------------------------------------- picking

  const handlePick = useCallback(
    (hit: SearchHit) => {
      const endpoint = hitToEndpoint(hit);
      patch(sheet === "origin" ? { origin: endpoint } : { destination: endpoint });
      setSheet(null);
    },
    [sheet, patch]
  );

  const handleMapClick = useCallback(
    (lat: number, lon: number) => {
      if (!pinMode) return;
      const pin: Endpoint = {
        id: `pin:${lat.toFixed(5)},${lon.toFixed(5)}`,
        name: origin ? "Điểm đến đã chọn" : "Vị trí đã chọn",
        lat,
        lon,
      };
      patch(origin ? { destination: pin } : { origin: pin });
      setPinMode(false);
    },
    [pinMode, origin, patch]
  );

  useEffect(() => {
    if (geo.status === "granted" && geo.lat !== null && geo.lon !== null) {
      patch({
        origin: { id: "gps", name: "Vị trí của bạn", lat: geo.lat, lon: geo.lon },
      });
    }
  }, [geo.status, geo.lat, geo.lon, patch]);

  // ------------------------------------------------------------------ saving

  const handleSave = useCallback(async () => {
    setSaving(true);
    setNotice(null);
    try {
      // A draft built from the Map tab has no trip behind it yet; create one
      // named after the destination rather than making the user go and do it.
      let targetId = tripId;
      if (!targetId) {
        const trip = await apiCreateTrip({
          title: destination ? `Chuyến đi ${destination.name}` : "Chuyến đi mới",
          destination: destination?.name ?? null,
          status: "planning",
        });
        targetId = trip.id;
      }

      await saveRoutePlan(targetId, {
        name: "",
        origin: origin ? { ...origin, kind: "attraction", province: "", order: 0 } : null,
        destination: destination
          ? { ...destination, kind: "attraction", province: "", order: 0 }
          : null,
        stops,
        geometry,
        geometry_source: geometrySource,
        corridor_km: corridorKm,
        total_distance_km: distanceKm,
        total_duration_min: durationMin,
        optimize_order: optimizeOrder,
      });

      if (targetId !== tripId) {
        // Re-open on the trip's own URL so later saves update it in place, and
        // clear the draft now that it lives server-side.
        try {
          localStorage.removeItem(DRAFT_KEY);
        } catch {
          /* storage unavailable */
        }
        navigate(`/planner/${targetId}`, { replace: true });
      }
      setNotice("Đã lưu lộ trình.");
    } catch (err) {
      setNotice(
        err instanceof OfflineQueuedError
          ? "Đã lưu offline - sẽ đồng bộ khi có mạng."
          : "Không lưu được lộ trình."
      );
    } finally {
      setSaving(false);
    }
  }, [
    tripId, navigate, origin, destination, stops, geometry, geometrySource,
    corridorKm, distanceKm, durationMin, optimizeOrder,
  ]);

  const handleAskAgent = useCallback(() => {
    const names = stops.map((s) => s.name);
    const seedMessage = origin && destination
      ? `Tôi đã tự vẽ một lộ trình trên bản đồ: đi từ ${origin.name} đến ${destination.name}` +
        (names.length ? `, dừng ở ${names.join(", ")}` : "") +
        `. Tổng khoảng ${distanceKm ?? "?"} km. Hãy xem lộ trình của tôi và lập kế hoạch theo ngày giúp tôi.`
      : "Tôi muốn lập kế hoạch từ lộ trình tôi vẽ trên bản đồ.";
    navigate(tripId ? `/chat/${tripId}` : "/chat", { state: { seedMessage } });
  }, [origin, destination, stops, distanceKm, tripId, navigate]);

  // ------------------------------------------------------------------ render

  const mapBounds = useMemo(() => {
    const points: LatLon[] = [...geometry];
    if (origin) points.push([origin.lat, origin.lon]);
    if (destination) points.push([destination.lat, destination.lon]);
    return boundsOf(points, 5);
  }, [geometry, origin, destination]);

  const step = !origin ? "origin" : !destination ? "destination" : "stops";

  if (catalog.progress.phase === "error") {
    return (
      <div className="flex h-full flex-col">
        <AppBar />
        <main className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <p className="text-sm text-gray-600">{catalog.error}</p>
          <Button onClick={() => void catalog.reload()} icon={<RefreshCw className="size-4" />}>
            Thử lại
          </Button>
        </main>
        <BottomNav />
      </div>
    );
  }

  if (!catalog.ready) {
    const { loaded, total, phase } = catalog.progress;
    const pct = total ? Math.round((loaded / total) * 100) : 0;
    return (
      <div className="flex h-full flex-col">
        <AppBar />
        <main className="flex flex-1 flex-col items-center justify-center gap-3 px-8 text-center">
          <Spinner />
          <p className="text-sm text-gray-600">
            {phase === "checking" ? "Đang kiểm tra dữ liệu địa điểm..." : "Đang tải bản đồ địa điểm..."}
          </p>
          {total > 0 && (
            <>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface">
                <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} />
              </div>
              <p className="text-xs text-gray-400">
                {loaded.toLocaleString("vi-VN")} / {total.toLocaleString("vi-VN")} địa điểm
              </p>
            </>
          )}
          <p className="text-xs text-gray-400">Chỉ tải một lần, sau đó dùng được offline.</p>
        </main>
        <BottomNav />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <AppBar />

      <div className="relative h-[46%] shrink-0">
        <MapView center={VIETNAM_CENTER} zoom={VIETNAM_ZOOM}>
          <RouteLine geometry={geometry} source={geometrySource} />
          <PlaceMarkers
            places={candidates}
            selectedIds={selectedIds}
            onToggle={toggleStop}
            orderById={orderById}
          />
          {origin && (
            <EndpointMarker role="origin" lat={origin.lat} lon={origin.lon} name={origin.name} />
          )}
          {destination && (
            <EndpointMarker
              role="destination"
              lat={destination.lat}
              lon={destination.lon}
              name={destination.name}
            />
          )}
          <FitBounds bounds={mapBounds} />
          <MapClickHandler onPick={handleMapClick} />
        </MapView>

        {pinMode && (
          <p
            className="pointer-events-none absolute inset-x-3 top-3 z-[500] rounded-lg bg-primary/95
              px-3 py-2 text-center text-xs font-medium text-white shadow"
          >
            Chạm lên bản đồ để chọn vị trí
          </p>
        )}
      </div>

      <main className="relative flex-1 overflow-y-auto">
        {step === "origin" && (
          <OriginPrompt
            geo={geo}
            onUseGps={geo.request}
            onSearch={() => setSheet("origin")}
            onDropPin={() => setPinMode((p) => !p)}
            pinMode={pinMode}
          />
        )}

        {step === "destination" && (
          <div className="space-y-3 p-4">
            <div className="flex items-center gap-2 rounded-xl bg-surface px-3 py-2.5">
              <MapPin className="size-4 shrink-0 text-emerald-600" />
              <span className="min-w-0 flex-1 truncate text-sm text-gray-800">{origin?.name}</span>
              <button
                type="button"
                onClick={() => patch({ origin: null })}
                className="shrink-0 text-xs font-medium text-primary"
              >
                Đổi
              </button>
            </div>
            <h2 className="text-sm font-semibold text-primary-dark">Bạn muốn đi đâu?</h2>
            <Button
              fullWidth
              size="lg"
              onClick={() => setSheet("destination")}
              icon={<Flag className="size-4" />}
            >
              Chọn điểm đến
            </Button>
            <Button
              fullWidth
              variant="secondary"
              onClick={() => setPinMode((p) => !p)}
              icon={<MapPin className="size-4" />}
            >
              {pinMode ? "Chạm lên bản đồ..." : "Chọn trên bản đồ"}
            </Button>
          </div>
        )}

        {step === "stops" && (
          <>
            <div className="flex items-center gap-2 border-b border-blue-100 px-4 py-2.5 text-sm">
              <span className="min-w-0 flex-1 truncate text-gray-800">{origin?.name}</span>
              <ArrowRight className="size-3.5 shrink-0 text-gray-400" />
              <span className="min-w-0 flex-1 truncate text-right text-gray-800">
                {destination?.name}
              </span>
              <button
                type="button"
                onClick={() => setDraft({ ...EMPTY_DRAFT, corridorKm, optimizeOrder })}
                className="shrink-0 text-xs font-medium text-primary"
              >
                Đặt lại
              </button>
            </div>
            <CorridorSlider
              value={corridorKm}
              onChange={(km) => patch({ corridorKm: km })}
              disabled={geometry.length < 2}
            />
            <StopList
              selected={stops}
              candidates={candidates}
              onAdd={toggleStop}
              onRemove={(id) =>
                patch({ stops: stops.filter((s) => s.id !== id).map((s, i) => ({ ...s, order: i })) })
              }
              onMove={moveStop}
              optimizeOrder={optimizeOrder}
            />
          </>
        )}

      </main>

      {/* Sibling of <main> so the sheet covers the map too: the app shell in
          App.tsx is the positioned ancestor. */}
      <DestinationSearch
        open={sheet !== null}
        title={sheet === "origin" ? "Tìm điểm xuất phát" : "Tìm điểm đến"}
        search={catalog.search}
        onPick={handlePick}
        onClose={() => setSheet(null)}
      />

      {notice && (
        <p className="bg-surface px-4 py-2 text-center text-xs text-primary-dark">{notice}</p>
      )}

      {step === "stops" && (
        <PlannerSummary
          distanceKm={distanceKm}
          durationMin={durationMin}
          stopCount={stops.length}
          geometrySource={geometrySource}
          routing={routing}
          optimizeOrder={optimizeOrder}
          onToggleOptimize={() => patch({ optimizeOrder: !optimizeOrder })}
          onSave={() => void handleSave()}
          onAskAgent={handleAskAgent}
          saving={saving}
          saveLabel={tripId ? "Lưu" : "Lưu vào chuyến đi"}
        />
      )}

      <BottomNav />
    </div>
  );
}

/** Re-sort the stop list to match the order OSRM returned. */
function reorderStops(
  current: RouteStopRef[],
  routed: { name: string; arrival_order: number }[]
): RouteStopRef[] {
  const rank = new Map(routed.map((s) => [s.name, s.arrival_order]));
  const next = [...current].sort(
    (a, b) => (rank.get(a.name) ?? 0) - (rank.get(b.name) ?? 0)
  );
  const unchanged = next.every((s, i) => s.id === current[i]?.id);
  // Returning the same array keeps the routing effect from looping.
  return unchanged ? current : next.map((s, i) => ({ ...s, order: i }));
}
