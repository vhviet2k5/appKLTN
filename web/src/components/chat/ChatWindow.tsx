import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { sendAnswer, streamChat } from "../../lib/api";
import type { AskUserEvent, ChatEvent } from "../../lib/types";
import { ChatInputBar } from "./ChatInput";
import { EventRenderer } from "./EventRenderer";
import { MessageBubble } from "./MessageBubble";

type Item = { kind: "event"; event: ChatEvent } | { kind: "user"; text: string };

interface ChatWindowProps {
  tripId?: string | null;
  /** Optional first message auto-sent when the window opens (create-plan flow). */
  seedMessage?: string | null;
}

export function ChatWindow({ tripId = null, seedMessage = null }: ChatWindowProps) {
  const [items, setItems] = useState<Item[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [pendingAsk, setPendingAsk] = useState<AskUserEvent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seededRef = useRef(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [items, streaming]);

  const runStream = useCallback(
    async (message: string) => {
      setItems((prev) => [...prev, { kind: "user", text: message }]);
      setStreaming(true);
      setError(null);
      await streamChat(message, sessionId, tripId, {
        onSessionId: setSessionId,
        onEvent: (event) => {
          setItems((prev) => [...prev, { kind: "event", event }]);
          if (event.type === "ask_user") setPendingAsk(event);
        },
        onDone: () => setStreaming(false),
        onError: (msg) => {
          setError(msg);
          setStreaming(false);
        },
      });
    },
    [sessionId, tripId]
  );

  const handleSend = useCallback(
    (text: string) => {
      if (streaming && !pendingAsk) return;
      void runStream(text);
    },
    [runStream, streaming, pendingAsk]
  );

  const handleAskAnswer = useCallback(
    (questionId: string, answer: string) => {
      if (!sessionId) return;
      setItems((prev) => [...prev, { kind: "user", text: answer }]);
      setPendingAsk(null);
      void sendAnswer(sessionId, questionId, answer);
    },
    [sessionId]
  );

  useEffect(() => {
    if (!seededRef.current && seedMessage) {
      seededRef.current = true;
      void runStream(seedMessage);
    }
  }, [seedMessage, runStream]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 space-y-3 overflow-y-auto px-3 py-4">
        {items.length === 0 && !streaming && (
          <div className="mt-10 text-center">
            <p className="text-sm font-medium text-gray-500">Bạn muốn đi đâu ở Việt Nam?</p>
            <p className="mt-1 text-xs text-gray-400">
              Thử: "2 ngày ở Hạ Long cuối tuần sau" hoặc "Đi biển, bờ biển nào đẹp tháng này?"
            </p>
          </div>
        )}
        {items.map((item, i) =>
          item.kind === "user" ? (
            <MessageBubble key={i} role="user" text={item.text} />
          ) : item.event.type === "agent_message" ? (
            <MessageBubble key={i} role="assistant" text={item.event.text} />
          ) : (
            <div key={i} className="flex justify-start pl-9">
              <EventRenderer
                event={item.event}
                onAskAnswer={handleAskAnswer}
                askDisabled={
                  item.event.type === "ask_user" && pendingAsk !== null && pendingAsk.question_id !== item.event.question_id
                }
              />
            </div>
          )
        )}
        {streaming && (
          <div className="flex items-center gap-2 pl-9 text-xs text-gray-400">
            <Loader2 className="size-3.5 animate-spin" /> Trợ lý đang xử lý...
          </div>
        )}
        {error && <p className="px-4 py-2 text-xs text-red-600">{error}</p>}
        <div ref={bottomRef} />
      </div>
      <ChatInputBar onSend={handleSend} disabled={streaming && !pendingAsk} />
    </div>
  );
}
