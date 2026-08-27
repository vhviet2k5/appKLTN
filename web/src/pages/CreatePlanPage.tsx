import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Map } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import { Button, Input, Textarea } from "../components/ui";

interface WizardState {
  title: string;
  destination: string;
  start_date: string;
  end_date: string;
  notes: string;
}

const EMPTY: WizardState = { title: "", destination: "", start_date: "", end_date: "", notes: "" };

/** Builds the first chat message from whatever hints the user gave, if any.
 * Nothing here is required - the agent figures out the rest (destination,
 * dates, preferences, ...) by asking the user directly in chat. */
function buildSeedMessage(state: WizardState): string {
  const parts: string[] = [];
  if (state.title.trim()) parts.push(`tên chuyến đi: "${state.title.trim()}"`);
  if (state.destination.trim()) parts.push(`điểm đến: ${state.destination.trim()}`);
  if (state.start_date && state.end_date) parts.push(`ngày đi: ${state.start_date} đến ${state.end_date}`);
  else if (state.start_date) parts.push(`khởi hành khoảng ${state.start_date}`);
  if (state.notes.trim()) parts.push(`sở thích: ${state.notes.trim()}`);

  if (!parts.length) {
    return "Tôi muốn lên kế hoạch cho một chuyến đi ở Việt Nam nhưng chưa quyết định chi tiết. Hãy hỏi tôi những gì bạn cần biết (điểm đến, ngày đi, sở thích) rồi giúp tôi lập kế hoạch.";
  }
  return `Tôi muốn lên kế hoạch cho một chuyến đi. Đây là những gì tôi đã biết - ${parts.join("; ")}. Hãy hỏi thêm nếu cần, kiểm tra điều kiện thời tiết/tình hình rồi lập kế hoạch giúp tôi.`;
}

/** Create-plan flow: optionally capture a few hints, then jump into the agent chat. */
export function CreatePlanPage() {
  const navigate = useNavigate();
  const [state, setState] = useState<WizardState>(EMPTY);
  const [loading, setLoading] = useState(false);

  const set = (key: keyof WizardState) => (e: { target: { value: string } }) =>
    setState((s) => ({ ...s, [key]: e.target.value }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    navigate("/chat", { state: { seedMessage: buildSeedMessage(state) } });
  };

  return (
    <div className="flex h-full flex-col">
      <AppBar />
      <main className="flex-1 overflow-y-auto px-4 py-4">
        <form onSubmit={submit} className="mx-auto max-w-md space-y-4">
          <h2 className="text-base font-semibold text-primary-dark">Kế hoạch chuyến đi mới</h2>
          <p className="text-xs text-gray-400">
            Mọi mục bên dưới đều không bắt buộc - trợ lý sẽ hỏi thêm những gì còn thiếu.
          </p>
          <Input label="Tên chuyến đi (không bắt buộc)" name="title" placeholder="Hè ở Hạ Long" value={state.title} onChange={set("title")} />
          <Input
            label="Điểm đến (không bắt buộc)"
            name="destination"
            placeholder="Vịnh Hạ Long"
            value={state.destination}
            onChange={set("destination")}
          />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Ngày bắt đầu" name="start_date" type="date" value={state.start_date} onChange={set("start_date")} />
            <Input label="Ngày kết thúc" name="end_date" type="date" value={state.end_date} onChange={set("end_date")} />
          </div>
          <Textarea
            label="Trợ lý cần biết thêm gì không? (không bắt buộc)"
            name="notes"
            rows={3}
            placeholder="Thích hải sản, tránh chỗ đông, tiết kiệm chi phí..."
            value={state.notes}
            onChange={set("notes")}
          />
          <Button type="submit" fullWidth size="lg" loading={loading} icon={<ArrowRight className="size-4" />}>
            Lên kế hoạch cùng trợ lý
          </Button>
          <Button
            type="button"
            fullWidth
            variant="secondary"
            onClick={() => navigate("/planner")}
            icon={<Map className="size-4" />}
          >
            Tự lên kế hoạch trên bản đồ
          </Button>
        </form>
      </main>
      <BottomNav />
    </div>
  );
}
