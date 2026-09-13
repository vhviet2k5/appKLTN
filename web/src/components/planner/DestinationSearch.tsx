import { useEffect, useMemo, useRef, useState } from "react";
import { MapPin, Search, X } from "lucide-react";
import type { SearchHit } from "../../lib/placesDb";
import { kindLabel } from "../map/markers";

const REGION_LABEL: Record<string, string> = {
  north: "Miền Bắc",
  central: "Miền Trung",
  south: "Miền Nam",
};

interface DestinationSearchProps {
  open: boolean;
  title: string;
  placeholder?: string;
  search: (query: string, limit?: number) => SearchHit[];
  onPick: (hit: SearchHit) => void;
  onClose: () => void;
}

/** Bottom sheet searching the offline catalog across provinces and places. */
export function DestinationSearch({
  open,
  title,
  placeholder = "Tìm tỉnh, thành phố hoặc địa điểm...",
  search,
  onPick,
  onClose,
}: DestinationSearchProps) {
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery("");
      // Timeout lets the sheet finish mounting before stealing focus, which
      // stops mobile keyboards from opening against a half-rendered panel.
      const id = setTimeout(() => inputRef.current?.focus(), 50);
      return () => clearTimeout(id);
    }
  }, [open]);

  const hits = useMemo(() => (query.trim() ? search(query, 30) : []), [query, search]);

  if (!open) return null;

  return (
    <div className="absolute inset-0 z-[1000] flex flex-col bg-white">
      <header className="flex items-center gap-2 border-b border-blue-100 px-3 py-2">
        <Search className="size-4 shrink-0 text-gray-400" />
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={placeholder}
          aria-label={title}
          className="min-w-0 flex-1 bg-transparent py-1.5 text-base outline-none placeholder:text-gray-400"
        />
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng"
          className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100"
        >
          <X className="size-4" />
        </button>
      </header>

      <div className="flex-1 overflow-y-auto">
        {!query.trim() && (
          <p className="px-4 py-6 text-center text-xs text-gray-400">
            Gõ không dấu cũng được - "da lat", "ha long", "sapa".
          </p>
        )}
        {query.trim() && hits.length === 0 && (
          <p className="px-4 py-6 text-center text-xs text-gray-400">
            Không tìm thấy "{query}".
          </p>
        )}
        <ul>
          {hits.map((hit) => (
            <li key={`${hit.kind}:${hit.id}`}>
              <button
                type="button"
                onClick={() => onPick(hit)}
                className="flex w-full items-start gap-3 border-b border-gray-50 px-4 py-3 text-left
                  transition-colors active:bg-surface"
              >
                <MapPin
                  className={`mt-0.5 size-4 shrink-0 ${
                    hit.kind === "province" ? "text-primary" : "text-gray-400"
                  }`}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-gray-900">
                    {hit.name}
                  </span>
                  <span className="block truncate text-xs text-gray-400">
                    {hit.kind === "province"
                      ? `${REGION_LABEL[hit.province?.region ?? ""] ?? "Việt Nam"} · ${hit.subtitle}`
                      : `${kindLabel(hit.place?.kind ?? "")} · ${hit.subtitle}`}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
