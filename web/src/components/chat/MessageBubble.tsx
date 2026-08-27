import { Bot } from "lucide-react";
import { memo } from "react";

interface MessageBubbleProps {
  role: "user" | "assistant" | "system";
  text: string;
}

export const MessageBubble = memo(function MessageBubble({ role, text }: MessageBubbleProps) {
  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm leading-relaxed text-white">
          {text}
        </div>
      </div>
    );
  }
  return (
    <div className="flex items-start gap-2">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface">
        <Bot className="size-4 text-primary" />
      </span>
      <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-tl-md bg-blue-50 px-4 py-2.5 text-sm leading-relaxed text-gray-800">
        {text}
      </div>
    </div>
  );
});
