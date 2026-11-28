"use client";

import { useEffect, useRef, useState } from "react";
import type { LayerGroup, Map as LeafletMap } from "leaflet";

import "leaflet/dist/leaflet.css";

export type MapPin = {
  id: string;
  latitude: number;
  longitude: number;
  label: string;
  kind: "field" | "stay" | "eat" | "hangout" | "activity" | "parking" | "tip" | "draft";
};

/** Family-tip fills stay dark so they read on the beige map. Field stays navy. */
const COLOR: Record<MapPin["kind"], string> = {
  field: "#14284B",
  stay: "#645216",
  eat: "#1D533A",
  hangout: "#692E1C",
  activity: "#1E40AF",
  parking: "#3F3A36",
  tip: "#78716C",
  draft: "#B45309",
};

const LABEL: Record<MapPin["kind"], string> = {
  field: "Field",
  stay: "Stay",
  eat: "Restaurant",
  hangout: "Hangout",
  activity: "Activity",
  parking: "Sideline and parking",
  tip: "Tip",
  draft: "This tip",
};

/** White glyphs, 12px, drawn for a colored map dot. */
const GLYPH: Record<MapPin["kind"], string> = {
  field:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="1"/><path d="M12 5v14M3 12h18"/></svg>',
  stay:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 20v-8a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v8"/><path d="M4 10V6a2 2 0 0 1 2-2h5a2 2 0 0 1 2 2v4"/><path d="M2 18h20"/></svg>',
  eat:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 3v7a2 2 0 0 0 4 0V3"/><path d="M6 3v18"/><path d="M16 3c2 3 3 5 3 8v10"/><path d="M16 11h3"/></svg>',
  hangout:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8h12v5a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V8z"/><path d="M8 8V6a2 2 0 0 1 2-2h1"/><path d="M8 21h8"/><path d="M12 17v4"/></svg>',
  activity:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/></svg>',
  parking:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 21V3h6a5 5 0 0 1 0 10H7"/></svg>',
  tip:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21s7-6 7-11a7 7 0 1 0-14 0c0 5 7 11 7 11z"/><circle cx="12" cy="10" r="2"/></svg>',
  draft:
    '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
};

export const SAVED_PIN_KINDS: MapPin["kind"][] = ["field", "stay", "eat", "hangout", "activity", "parking"];

export function pinMarkup(kind: MapPin["kind"], size = 22): string {
  const color = COLOR[kind];
  return `<span data-pin="${kind}" style="display:flex;align-items:center;justify-content:center;width:${size}px;height:${size}px;border-radius:9999px;background:${color};border:2px solid #fff;box-shadow:0 1px 2px rgba(20,40,75,.35)">${GLYPH[kind]}</span>`;
}

export function MapLegend({ kinds = SAVED_PIN_KINDS }: { kinds?: MapPin["kind"][] }) {
  return (
    <ul className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-stone-500" aria-label="Map key">
      {kinds.map((kind) => (
        <li key={kind} className="inline-flex items-center gap-1.5">
          <span className="inline-flex" aria-hidden="true" dangerouslySetInnerHTML={{ __html: pinMarkup(kind, 16) }} />
          {LABEL[kind]}
        </li>
      ))}
    </ul>
  );
}

export function FieldMap({
  pins,
  focusId,
  className = "h-80",
  boundsPadding = 28,
}: {
  pins: MapPin[];
  focusId?: string;
  className?: string;
  boundsPadding?: number;
}) {
  const nodeRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LeafletMap | null>(null);
  const layerRef = useRef<LayerGroup | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const node = nodeRef.current;
    if (!node) return;
    let cancelled = false;
    let map: LeafletMap | null = null;
    void import("leaflet").then((leaflet) => {
      if (cancelled) return;
      const L = leaflet.default;
      map = L.map(node, { scrollWheelZoom: false }).setView([39.8, -98.5], 4);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        maxZoom: 18,
      }).addTo(map);
      layerRef.current = L.layerGroup().addTo(map);
      mapRef.current = map;
      setReady(true);
    });
    return () => {
      cancelled = true;
      map?.remove();
      mapRef.current = null;
      layerRef.current = null;
      setReady(false);
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    const node = nodeRef.current;
    if (!ready || !map || !layer || !node) return;
    let cancelled = false;
    let observer: ResizeObserver | null = null;
    void import("leaflet").then((leaflet) => {
      if (cancelled) return;
      const L = leaflet.default;
      layer.clearLayers();
      for (const pin of pins) {
        const marker = L.marker([pin.latitude, pin.longitude], {
          icon: L.divIcon({
            className: "",
            html: pinMarkup(pin.kind),
            iconSize: [22, 22],
            iconAnchor: [11, 11],
          }),
          zIndexOffset: pin.kind === "draft" || pin.kind === "field" ? 500 : 0,
        });
        marker.bindTooltip(pin.label, { direction: "top" });
        marker.addTo(layer);
      }
      const frame = () => {
        map.invalidateSize({ animate: false });
        const focus = pins.find((pin) => pin.id === focusId);
        if (focus) {
          map.setView([focus.latitude, focus.longitude], 13, { animate: false });
        } else if (pins.length === 1) {
          map.setView([pins[0].latitude, pins[0].longitude], 13, { animate: false });
        } else if (pins.length > 1) {
          map.fitBounds(
            pins.map((pin) => [pin.latitude, pin.longitude] as [number, number]),
            { padding: [boundsPadding, boundsPadding], maxZoom: 13, animate: false },
          );
        }
      };
      frame();
      let width = node.clientWidth;
      let height = node.clientHeight;
      observer = new ResizeObserver(() => {
        const nextWidth = node.clientWidth;
        const nextHeight = node.clientHeight;
        if (nextWidth === width && nextHeight === height) return;
        width = nextWidth;
        height = nextHeight;
        frame();
      });
      observer.observe(node);
    });
    return () => {
      cancelled = true;
      observer?.disconnect();
    };
  }, [boundsPadding, pins, focusId, ready]);

  return (
    <div className={`places-map relative z-0 overflow-hidden rounded-2xl border border-stone-200 bg-stone-100 ${className} [&_.leaflet-bottom]:!z-[2] [&_.leaflet-pane]:!z-[1] [&_.leaflet-top]:!z-[2]`}>
      <div ref={nodeRef} className="h-full w-full" />
    </div>
  );
}
