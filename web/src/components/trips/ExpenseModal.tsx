import { useEffect, useState, type FormEvent } from "react";
import { Button, Input, Modal } from "../ui";
import { categoryLabel } from "../../lib/labels";
import type { ExpenseRow } from "../../lib/types";

export const EXPENSE_CATEGORIES = ["food", "transport", "ticket", "hotel", "shopping", "other"] as const;

interface Props {
  open: boolean;
  tripId: string;
  expense?: ExpenseRow | null;
  knownLocations?: string[];
  onClose: () => void;
  onSubmit: (values: ExpenseFormValues) => Promise<void>;
}

export interface ExpenseFormValues {
  location: string;
  description: string;
  amount: string;
  category: string;
  spent_at: string;
}

export function ExpenseModal({ open, tripId, expense, knownLocations = [], onClose, onSubmit }: Props) {
  const [values, setValues] = useState<ExpenseFormValues>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setValues(
      expense
        ? {
            location: expense.location,
            description: expense.description,
            amount: String(expense.amount),
            category: expense.category,
            spent_at: expense.spent_at ?? today(),
          }
        : { ...EMPTY_FORM, spent_at: today() }
    );
  }, [open, expense]);

  const set = (key: keyof ExpenseFormValues) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [key]: e.target.value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const amount = Number(values.amount);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError("Số tiền phải lớn hơn 0.");
      return;
    }
    setSaving(true);
    try {
      await onSubmit(values);
      onClose();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Không lưu được ghi chú chi phí.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={expense ? "Sửa ghi chú chi phí" : "Thêm chi phí"}>
      <form onSubmit={submit} className="space-y-3">
        <Input
          label="Số tiền (VNĐ)"
          name="amount"
          inputMode="numeric"
          required
          placeholder="150000"
          value={values.amount}
          onChange={set("amount")}
        />
        <div className="grid grid-cols-2 gap-3">
          <Input
            label="Địa điểm"
            name="location"
            list={`locations-${tripId}`}
            placeholder="Chợ Bến Thành"
            value={values.location}
            onChange={set("location")}
          />
          <datalist id={`locations-${tripId}`}>
            {knownLocations
              .filter((loc) => loc !== "unassigned")
              .map((loc) => (
                <option key={loc} value={loc} />
              ))}
          </datalist>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-gray-600">Loại chi phí</span>
            <select
              name="category"
              value={values.category}
              onChange={set("category")}
              className="w-full rounded-lg border border-blue-200 bg-white px-3 py-2 text-base focus:border-primary focus:outline-none"
            >
              {EXPENSE_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {categoryLabel(c)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <Input label="Mô tả" name="description" placeholder="Ăn hải sản" value={values.description} onChange={set("description")} />
        <Input label="Ngày chi" name="spent_at" type="date" value={values.spent_at} onChange={set("spent_at")} />
        {error && (
          <p role="alert" className="text-xs font-medium text-red-600">
            {error}
          </p>
        )}
        <Button type="submit" fullWidth loading={saving}>
          Lưu ghi chú
        </Button>
      </form>
    </Modal>
  );
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

const EMPTY_FORM: ExpenseFormValues = { location: "", description: "", amount: "", category: "food", spent_at: "" };
