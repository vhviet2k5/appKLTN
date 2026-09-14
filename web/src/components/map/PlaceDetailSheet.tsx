import { useEffect, useState } from "react";
import { MapPin, Navigation, X } from "lucide-react";
import { Badge, Button } from "../ui";
import { kindLabel } from "./markers";
import { usePlaceMeta } from "../../hooks/usePlaceMeta";

/** Everything the sheet needs to identify a pin. Catalog places qualify
 *  directly; callers can add `province` / `distance_from_route_km`. */
export interface PlaceDetailPlace {
  id: string;
  name: string;
  kind: string;
  province?: string;
  distance_from_route_km?: number | null;
}

interface PlaceDetailSheetProps {
  place: PlaceDetailPlace | null;
  onClose: () => void;
  /** Primary action under the metadata (the planner wires "add to route").
   *  `selected` restyles it as a remove action. */
  action?: { label: string; onClick: () => void; selected?: boolean };
}

/** Bottom sheet shown when a map pin is tapped: curated photo gallery plus
 *  metadata (kind, province, tags, description) and the primary action. */
export function PlaceDetailSheet({ place, onClose, action }: PlaceDetailSheetProps) {
  const metaById = usePlaceMeta(place ? [place.id] : []);
  const meta = place ? metaById[place.id] : undefined;

  useEffect(() => {
    if (!place) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [place, onClose]);

  if (!place) return null;

  const images = meta?.images ?? [];
  const tags = meta?.tags ?? [];
  const description = meta?.description?.trim() ?? "";

  return (
    <div className="absolute inset-0 z-[1000] flex flex-col justify-end">
      <button
        type="button"
        aria-label="Đóng"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-slate-900/40"
      />
      <section
        role="dialog"
        aria-label={`Thông tin ${place.name}`}
        className="animate-[sheet-up_0.22s_ease-out] relative flex max-h-[80%] flex-col
          overflow-hidden rounded-t-2xl bg-white shadow-2xl"
      >
        <Gallery images={images} name={place.name} />

        <div className="flex items-start gap-3 px-4 pt-3">
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-base font-bold text-gray-900">{place.name}</h2>
            <p className="mt-0.5 flex items-center gap-1 text-xs text-gray-500">
              <MapPin className="size-3 shrink-0 text-primary" />
              {kindLabel(place.kind)}
              {place.province ? ` · ${place.province}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-2">
          {tags.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {tags.map((tag) => (
                <Badge key={tag}>{tag}</Badge>
              ))}
            </div>
          )}

          {description && (
            <p className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-gray-700">
              {description}
            </p>
          )}

          {place.distance_from_route_km != null && (
            <p className="mt-2.5 flex items-center gap-1.5 text-xs text-gray-500">
              <Navigation className="size-3 shrink-0 text-gray-400" />
              Cách tuyến đường {place.distance_from_route_km.toFixed(1)} km
            </p>
          )}

          {images.length === 0 && !description && tags.length === 0 && (
            <p className="mt-2 text-xs text-gray-400">
              Chưa có thông tin chi tiết cho địa điểm này.
            </p>
          )}
        </div>

        {action && (
          <div className="border-t border-blue-100 bg-white px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2.5">
            <Button
              fullWidth
              variant={action.selected ? "secondary" : "primary"}
              onClick={action.onClick}
            >
              {action.label}
            </Button>
          </div>
        )}
      </section>
    </div>
  );
}

function Gallery({ images, name }: { images: string[]; name: string }) {
  const [failed, setFailed] = useState<Set<number>>(new Set());

  useEffect(() => setFailed(new Set()), [images]);

  const alive = images.filter((_, i) => !failed.has(i));
  if (alive.length === 0) {
    return (
      <div
        className="flex h-36 items-center justify-center gap-2 bg-gradient-to-br
          from-primary-light/40 via-surface to-primary-light/25 text-primary-dark"
      >
        <MapPin className="size-6 opacity-60" />
        <span className="text-sm font-medium opacity-70">{name}</span>
      </div>
    );
  }

  return (
    <div className="relative">
      {/* Horizontal snap scroll: one swipe per photo, no carousel library. */}
      <div className="flex h-44 snap-x snap-mandatory overflow-x-auto">
        {images.map((src, i) =>
          failed.has(i) ? null : (
            <img
              key={src + i}
              src={src}
              alt={`${name} - ảnh ${i + 1}`}
              loading="lazy"
              draggable={false}
              onError={() => setFailed((prev) => new Set(prev).add(i))}
              className="h-full w-full min-w-full snap-center object-cover"
            />
          )
        )}
      </div>
      {alive.length > 1 && (
        <span className="absolute bottom-2 right-2 rounded-full bg-slate-900/60 px-2 py-0.5
          text-[10px] font-medium text-white">
          {alive.length} ảnh
        </span>
      )}
    </div>
  );
}
