import { HelpCircle, Send } from "lucide-react";
import { useState } from "react";
import { Button } from "../../ui";
import type { AskUserEvent } from "../../../lib/types";

interface AskUserCardProps {
  event: AskUserEvent;
  onAnswer: (questionId: string, answer: string) => void;
  disabled?: boolean;
}

/** Clarifying question with tappable option chips + optional free text. */
export function AskUserCard({ event, onAnswer, disabled }: AskUserCardProps) {
  const [text, setText] = useState("");

  const submitFreeText = () => {
    if (!text.trim() || !event.free_text_allowed || disabled) return;
    onAnswer(event.question_id, text.trim());
    setText("");
  };

  return (
    <div className="w-full rounded-2xl bg-surface p-4">
      <p className="mb-2 flex items-start gap-1.5 text-sm font-medium text-primary-dark">
        <HelpCircle className="mt-0.5 size-4 shrink-0" />
        {event.question}
      </p>
      {event.options.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {event.options.map((opt) => (
            <button
              key={opt.value}
              disabled={disabled}
              onClick={() => onAnswer(event.question_id, opt.value)}
              className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-xs
                font-medium text-blue-800 transition-colors hover:bg-primary hover:text-white
                disabled:cursor-not-allowed disabled:opacity-50"
            >
              {opt.label}
            </button>
          ))}
        </div>
      )}
      {event.free_text_allowed && (
        <div className="flex gap-2">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submitFreeText()}
            disabled={disabled}
            placeholder="Hoặc tự nhập câu trả lời..."
            className="min-w-0 flex-1 rounded-xl border border-blue-200 bg-white px-3 py-2 text-sm
              placeholder:text-gray-400 focus:border-primary focus:outline-none"
          />
          <Button size="sm" onClick={submitFreeText} disabled={disabled} icon={<Send className="size-3.5" />}>
            Gửi
          </Button>
        </div>
      )}
    </div>
  );
}
