import { Pencil, Plus, Trash2, Wallet } from "lucide-react";
import { Button, Card } from "../ui";
import { formatVnd } from "./TripCard";
import { categoryLabel } from "../../lib/labels";
import type { ExpenseRow } from "../../lib/types";

interface Props {
  expenses: ExpenseRow[];
  totalsByLocation: Record<string, number>;
  totalSpent: number;
  budget: number | null;
  pendingOffline: number;
  onAdd: () => void;
  onEdit: (expense: ExpenseRow) => void;
  onDelete: (expense: ExpenseRow) => void;
}

/** Costs tab: per-location totals + expense list. */
export function ExpensesTab({
  expenses,
  totalsByLocation,
  totalSpent,
  budget,
  pendingOffline,
  onAdd,
  onEdit,
  onDelete,
}: Props) {
  return (
    <div className="space-y-3">
      <Card>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Wallet className="size-5 text-primary" />
            <div>
              <p className="text-lg font-bold text-gray-900">{formatVnd(totalSpent)}</p>
              <p className="text-xs text-gray-500">
                đã chi{budget != null ? ` trên hạn mức ${formatVnd(budget)}` : ""}
              </p>
            </div>
          </div>
          <Button size="sm" icon={<Plus className="size-3.5" />} onClick={onAdd}>
            Thêm
          </Button>
        </div>
        {budget != null && budget > 0 && (
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-blue-50">
            <div
              className={`h-full rounded-full ${totalSpent > budget ? "bg-red-500" : "bg-primary"}`}
              style={{ width: `${Math.min(100, (totalSpent / budget) * 100)}%` }}
            />
          </div>
        )}
        {pendingOffline > 0 && (
          <p className="mt-2 text-xs text-amber-600">{pendingOffline} ghi chú đang chờ đồng bộ.</p>
        )}
      </Card>

      {Object.keys(totalsByLocation).length > 0 && (
        <Card title="Theo địa điểm">
          <ul className="space-y-1.5">
            {Object.entries(totalsByLocation).map(([loc, sum]) => (
              <li key={loc} className="flex items-center justify-between text-sm">
                <span className="truncate text-gray-700">{loc === "unassigned" ? "Chưa phân loại" : loc}</span>
                <span className="font-medium text-gray-900">{formatVnd(sum)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {expenses.length === 0 ? (
        <Card>
          <p className="text-center text-xs text-gray-500">Chưa có ghi chú chi phí nào - hãy thêm chi phí đầu tiên.</p>
        </Card>
      ) : (
        <ul className="space-y-2">
          {expenses.map((e) => (
            <li
              key={e.id}
              className="flex items-center justify-between rounded-xl border border-blue-100 bg-white px-3 py-2"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-gray-900">{e.description || categoryLabel(e.category)}</p>
                <p className="truncate text-xs text-gray-500">
                  {e.location || "không rõ địa điểm"} · {e.spent_at ?? ""} · {categoryLabel(e.category)}
                </p>
              </div>
              <div className="ml-3 flex shrink-0 items-center gap-1">
                <span className="text-sm font-semibold text-gray-900">{formatVnd(e.amount)}</span>
                <button
                  aria-label={`Sửa ghi chú "${e.description || categoryLabel(e.category)}"`}
                  onClick={() => onEdit(e)}
                  className="rounded-full p-1.5 text-gray-400 hover:bg-blue-50 hover:text-primary"
                >
                  <Pencil className="size-4" />
                </button>
                <button
                  aria-label={`Xóa ghi chú "${e.description || categoryLabel(e.category)}"`}
                  onClick={() => onDelete(e)}
                  className="rounded-full p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 className="size-4" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
