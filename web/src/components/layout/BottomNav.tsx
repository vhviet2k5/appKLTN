import { CalendarRange, Home, Map, MessageSquare, Plus } from "lucide-react";
import { NavLink } from "react-router-dom";

/** Split either side of the centre so the floating "create" button has a gap
 *  to sit in rather than covering a tab. */
const LEFT_TABS = [
  { to: "/", label: "Home", icon: Home },
  { to: "/planner", label: "Map", icon: Map },
];

const RIGHT_TABS = [
  { to: "/trips", label: "My trips", icon: CalendarRange },
  { to: "/chat", label: "Assistant", icon: MessageSquare },
];

function Tab({ to, label, icon: Icon }: (typeof LEFT_TABS)[number]) {
  return (
    <NavLink
      to={to}
      // `end` keeps Home from matching every route, and Map from staying lit
      // on /planner/:tripId is fine - that is still the planner.
      end={to === "/"}
      className={({ isActive }) =>
        `flex flex-1 flex-col items-center gap-0.5 py-2 text-xs font-medium ${
          isActive ? "text-primary" : "text-gray-400"
        }`
      }
    >
      <Icon className="size-5" />
      {label}
    </NavLink>
  );
}

/** Mobile-first bottom navigation. */
export function BottomNav() {
  return (
    <nav
      className="relative z-10 flex items-center justify-around border-t border-blue-100
        bg-white pb-[env(safe-area-inset-bottom)]"
    >
      {LEFT_TABS.map((tab) => (
        <Tab key={tab.to} {...tab} />
      ))}
      <span aria-hidden className="w-16 shrink-0" />
      {RIGHT_TABS.map((tab) => (
        <Tab key={tab.to} {...tab} />
      ))}
      <NavLink
        to="/create"
        aria-label="Create plan"
        className="absolute left-1/2 -top-6 -translate-x-1/2 rounded-full bg-primary p-4
          text-white shadow-lg shadow-primary/30 transition-transform active:scale-95"
      >
        <Plus className="size-6" />
      </NavLink>
    </nav>
  );
}
