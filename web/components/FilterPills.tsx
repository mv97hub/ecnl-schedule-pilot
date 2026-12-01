"use client";

import { CalendarDays, House, Plane } from "lucide-react";

import type { EventFilter, ScheduleFilter } from "@/lib/types";

const PILLS: { id: ScheduleFilter; label: string; icon: typeof CalendarDays }[] = [
  { id: "all", label: "All Games", icon: CalendarDays },
  { id: "home", label: "Home Games", icon: House },
  { id: "away", label: "Away Games", icon: Plane },
];

type FilterPillsProps = {
  value: ScheduleFilter;
  onChange: (filter: ScheduleFilter) => void;
};

export function FilterPills({ value, onChange }: FilterPillsProps) {
  return (
    <div className="flex flex-nowrap gap-1" role="tablist" aria-label="Schedule filters">
      {PILLS.map((pill) => {
        const Icon = pill.icon;
        const active = pill.id === value;
        return (
          <button
            key={pill.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(pill.id)}
            className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
              active
                ? "border-gold bg-gold text-navy shadow-sm"
                : "border-slate-200 bg-white text-slate-700 hover:border-gold hover:text-navy"
            }`}
          >
            <Icon className="size-3" />
            {pill.label}
          </button>
        );
      })}
    </div>
  );
}

const EVENTS: { id: EventFilter; label: string }[] = [
  { id: "all", label: "All events" },
  { id: "conference", label: "Conference" },
  { id: "showcase", label: "Showcases" },
  { id: "tournament", label: "Tournaments" },
  { id: "playoff", label: "Playoffs" },
];

export function EventPills({ value, onChange }: { value: EventFilter; onChange: (filter: EventFilter) => void }) {
  return (
    <div className="flex flex-nowrap gap-1 overflow-x-auto" role="tablist" aria-label="Event filters" data-event-filter={value}>
      {EVENTS.map((pill) => {
        const active = pill.id === value;
        return (
          <button
            key={pill.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(pill.id)}
            className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
              active
                ? "border-gold bg-gold text-navy shadow-sm"
                : "border-slate-200 bg-white text-slate-700 hover:border-gold hover:text-navy"
            }`}
          >
            {pill.label}
          </button>
        );
      })}
    </div>
  );
}
