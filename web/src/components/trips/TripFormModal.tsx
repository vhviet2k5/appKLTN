import { useEffect, useState, type FormEvent } from "react";
import { Button, Input, Modal, Textarea } from "../ui";
import { TRIP_STATUSES } from "../../lib/types";
import type { TripRow } from "../../lib/types";

interface Props {
  open: boolean;
  trip?: TripRow | null;
  onClose: () => void;
  onSubmit: (values: TripFormValues) => Promise<void>;
}

export interface TripFormValues {
  title: string;
  destination: string;
  status: string;
  start_date: string;
  end_date: string;
  budget: string;
  notes: string;
}

const EMPTY: TripFormValues = { title: "", destination: "", status: "draft", start_date: "", end_date: "", budget: "", notes: "" };

export function TripFormModal({ open, trip, onClose, onSubmit }: Props) {
  const [values, setValues] = useState<TripFormValues>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    setValues(
      trip
        ? {
            title: trip.title,
            destination: trip.destination ?? "",
            status: trip.status,
            start_date: trip.start_date ?? "",
            end_date: trip.end_date ?? "",
            budget: trip.budget?.toString() ?? "",
            notes: trip.notes ?? "",
          }
        : EMPTY
    );
  }, [open, trip]);

  const set = (key: keyof TripFormValues) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [key]: e.target.value }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!values.title.trim()) {
      setError("Title is required.");
      return;
    }
    setSaving(true);
    try {
      await onSubmit(values);
      onClose();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Could not save the trip.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={trip ? "Edit trip" : "New trip"}>
      <form onSubmit={submit} className="space-y-3">
        <Input label="Title" name="title" required value={values.title} onChange={set("title")} placeholder="Summer in Da Lat" />
        <Input label="Destination" name="destination" value={values.destination} onChange={set("destination")} placeholder="Da Lat" />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Start date" name="start_date" type="date" value={values.start_date} onChange={set("start_date")} />
          <Input label="End date" name="end_date" type="date" value={values.end_date} onChange={set("end_date")} />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-gray-600">Status</span>
            <select
              name="status"
              value={values.status}
              onChange={set("status")}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-primary focus:outline-none"
            >
              {TRIP_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <Input label="Budget (VND)" name="budget" inputMode="numeric" value={values.budget} onChange={set("budget")} placeholder="5000000" />
        </div>
        <Textarea label="Notes" name="notes" rows={2} value={values.notes} onChange={set("notes")} />
        {error && <p className="text-xs text-red-600">{error}</p>}
        <Button type="submit" fullWidth loading={saving}>
          {trip ? "Save changes" : "Create trip"}
        </Button>
      </form>
    </Modal>
  );
}
