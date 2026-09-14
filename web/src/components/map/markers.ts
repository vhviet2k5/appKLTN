/** Leaflet marker icons.
 *
 * Leaflet's bundled default icon resolves its PNGs by relative URL, which
 * breaks under a bundler. Rather than re-point those paths we draw every
 * marker as a `divIcon`, which also lets selection state be a class swap.
 */

import L from "leaflet";

export type MarkerRole = "origin" | "destination" | "selected" | "candidate";

const BASE =
  "flex items-center justify-center rounded-full border-2 border-white " +
  "font-semibold text-white shadow-md transition-transform";

const ROLE_CLASS: Record<MarkerRole, string> = {
  origin: `${BASE} size-7 bg-emerald-600 text-[11px]`,
  destination: `${BASE} size-7 bg-rose-600 text-[11px]`,
  selected: `${BASE} size-6 bg-primary text-[10px]`,
  // Muted and smaller: these are suggestions, not part of the plan yet.
  candidate: `${BASE} size-4 bg-slate-400/80 text-[0px]`,
};

const ROLE_SIZE: Record<MarkerRole, number> = {
  origin: 28,
  destination: 28,
  selected: 24,
  candidate: 16,
};

/** Cached because Leaflet re-creates markers on every render pass. */
const cache = new Map<string, L.DivIcon>();

export function placeIcon(role: MarkerRole, label = "", title = ""): L.DivIcon {
  const key = `${role}:${label}:${title}`;
  const hit = cache.get(key);
  if (hit) return hit;

  const size = ROLE_SIZE[role];
  // `title` doubles as a hover tooltip and the only way to tell the unnamed
  // circular pins apart (they carry no text).
  const titleAttr = title ? ` title="${escapeHtml(title)}"` : "";
  const icon = L.divIcon({
    className: "", // suppress Leaflet's own styling
    html: `<div class="${ROLE_CLASS[role]}"${titleAttr}>${escapeHtml(label)}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    popupAnchor: [0, -size / 2],
  });
  cache.set(key, icon);
  return icon;
}

function escapeHtml(value: string): string {
  return value.replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c
  );
}

/** Vietnamese labels for the catalog's `kind` vocabulary. */
export const KIND_LABEL: Record<string, string> = {
  attraction: "Điểm tham quan",
  viewpoint: "Ngắm cảnh",
  beach: "Bãi biển",
  museum: "Bảo tàng",
  historic: "Di tích",
  nature: "Thiên nhiên",
  waterfall: "Thác nước",
  mountain: "Núi",
  cave: "Hang động",
  hot_spring: "Suối nước nóng",
  park: "Công viên",
  religious: "Đền chùa",
  theme_park: "Khu vui chơi",
  artwork: "Nghệ thuật",
};

export function kindLabel(kind: string): string {
  return KIND_LABEL[kind] ?? kind;
}
