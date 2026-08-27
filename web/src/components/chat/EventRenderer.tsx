import type { ChatEvent } from "../../lib/types";
import { PlanCardView } from "./cards/PlanCardView";
import { WeatherCardView } from "./cards/WeatherCardView";
import { AskUserCard } from "./cards/AskUserCard";
import { MapCardView } from "./cards/MapCardView";
import { RefusalCardView, RouteCardView, SuggestionCardView, TrafficAlertView } from "./cards/SimpleCards";

interface EventRendererProps {
  event: ChatEvent;
  onAskAnswer?: (questionId: string, answer: string) => void;
  askDisabled?: boolean;
}

export function EventRenderer({ event, onAskAnswer, askDisabled }: EventRendererProps) {
  switch (event.type) {
    case "weather_card":
      return <WeatherCardView event={event} />;
    case "plan_card":
      return <PlanCardView event={event} />;
    case "route_card":
      return <RouteCardView event={event} />;
    case "map_card":
      return <MapCardView event={event} />;
    case "traffic_alert":
      return <TrafficAlertView level={event.level} reason={event.reason} />;
    case "suggestion":
      return <SuggestionCardView event={event} />;
    case "refusal":
      return <RefusalCardView event={event} />;
    case "ask_user":
      return onAskAnswer ? <AskUserCard event={event} onAnswer={onAskAnswer} disabled={askDisabled} /> : null;
    case "error":
      return <p className="w-full rounded-xl bg-red-50 px-4 py-2.5 text-xs text-red-600">{event.message}</p>;
    default:
      return null;
  }
}

/** Events rendered as plain chat bubbles instead of cards. */
export function bubbleText(event: ChatEvent): string | null {
  if (event.type === "agent_message") return event.text;
  if (event.type === "status") return null; // shown as typing indicator elsewhere
  return null;
}
