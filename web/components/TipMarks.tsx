"use client";

import { Bed, Car, Ticket, UtensilsCrossed } from "lucide-react";
import type { ReactNode } from "react";

import type { TipCategory } from "@/lib/types";

type MarkIconProps = { className?: string; "aria-hidden"?: "true" | boolean };
type MarkIcon = (props: MarkIconProps) => ReactNode;

export type RatingScores = {
  field_quality: number | null;
  referees: number | null;
  parent_vibe: number | null;
  parking_access: number | null;
  amenities: number | null;
};

const RATING_MARKS: { key: keyof RatingScores; label: string }[] = [
  { key: "field_quality", label: "Field" },
  { key: "referees", label: "Ref" },
  { key: "parent_vibe", label: "Sideline vibe" },
  { key: "parking_access", label: "Parking" },
  { key: "amenities", label: "Amen" },
];

export type TipCountMap = Record<TipCategory, number>;

type TipMark = {
  category: TipCategory;
  bucket: "hotels" | "restaurants" | "parking" | "hangouts" | "activities";
  label: string;
  icon: MarkIcon;
};

function SoccerBall({ className, "aria-hidden": hidden = "true" }: MarkIconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden={hidden}
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8.1 14.6 10l-.9 2.9h-3.4L9.4 10Z" />
      <path d="M12 8.1V3.2" />
      <path d="M14.6 10 19.4 8.4" />
      <path d="M13.7 12.9 16.4 17.6" />
      <path d="M10.3 12.9 7.6 17.6" />
      <path d="M9.4 10 4.6 8.4" />
    </svg>
  );
}

export const TIP_MARKS: TipMark[] = [
  { category: "HOTEL", bucket: "hotels", label: "Hotels", icon: Bed },
  { category: "RESTAURANT", bucket: "restaurants", label: "Restaurants", icon: UtensilsCrossed },
  { category: "SIDELINE_TIP", bucket: "parking", label: "Parking", icon: Car },
  { category: "COFFEE_GAP", bucket: "hangouts", label: "Hangouts", icon: Ticket },
  { category: "ACTIVITY", bucket: "activities", label: "Activities", icon: SoccerBall },
];

export function tipMark(category: TipCategory): TipMark {
  return TIP_MARKS.find((item) => item.category === category) ?? TIP_MARKS[0];
}

export function tipCountMap(tips: { category: string }[]): TipCountMap {
  const counts: TipCountMap = { HOTEL: 0, RESTAURANT: 0, SIDELINE_TIP: 0, COFFEE_GAP: 0, ACTIVITY: 0 };
  for (const tip of tips) {
    if (tip.category in counts) counts[tip.category as TipCategory] += 1;
  }
  return counts;
}

function scoreOrDash(value: number | null): string {
  return value == null ? "—" : value.toFixed(1);
}

export function RatingLine({ scores }: { scores: RatingScores }) {
  return (
    <p className="flex w-full flex-wrap items-baseline justify-between gap-x-2 gap-y-1 text-sm text-stone-500" data-rating-line>
      {RATING_MARKS.map((item) => (
        <span key={item.key} className="whitespace-nowrap" data-home-rating={item.key}>
          {item.label} {scoreOrDash(scores[item.key])}
        </span>
      ))}
    </p>
  );
}

export function TipCounts({ counts, spread = false, className = "" }: { counts: TipCountMap; spread?: boolean; className?: string }) {
  return (
    <span
      className={`flex items-center ${spread ? "w-full justify-between gap-2" : "flex-wrap gap-x-4 gap-y-2"} ${className}`}
      role="group"
      aria-label="Family tip counts"
    >
      {TIP_MARKS.map((item) => {
        const Icon = item.icon;
        const count = counts[item.category] ?? 0;
        return (
          <span
            key={item.category}
            className="inline-flex items-center gap-1 text-sm font-medium text-navy"
            data-tip-count={item.category}
            data-home-tip-count={item.bucket}
            aria-label={`${count} ${item.label}`}
          >
            <Icon className="size-4 shrink-0" aria-hidden="true" />
            <span className="tabular-nums">{count}</span>
          </span>
        );
      })}
    </span>
  );
}
