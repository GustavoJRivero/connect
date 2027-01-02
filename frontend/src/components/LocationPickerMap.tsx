import React, { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const DEFAULT_CENTER = { lat: -26.875545, lng: -60.219452 };

/**
 * Mapa para marcar la ubicación del servicio con un clic.
 * El punto elegido se informa como lat/lng; no usa íconos de imagen
 * para evitar problemas de assets con el bundler.
 */
export function LocationPickerMap(props: {
  value?: { lat: number; lng: number } | null;
  onPick: (lat: number, lng: number) => void;
  height?: number;
}) {
  const divRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markerRef = useRef<L.CircleMarker | null>(null);
  const onPickRef = useRef(props.onPick);
  onPickRef.current = props.onPick;

  useEffect(() => {
    if (!divRef.current || mapRef.current) return;
    const start = props.value ?? DEFAULT_CENTER;
    const map = L.map(divRef.current, { attributionControl: false, zoomControl: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19 }).addTo(map);
    L.control.attribution({ prefix: false }).addAttribution("© OpenStreetMap").addTo(map);
    map.setView([start.lat, start.lng], props.value ? 17 : 14);
    map.on("click", (event: L.LeafletMouseEvent) => {
      onPickRef.current(event.latlng.lat, event.latlng.lng);
    });
    mapRef.current = map;
    setTimeout(() => map.invalidateSize(), 50);
    return () => {
      map.remove();
      mapRef.current = null;
      markerRef.current = null;
    };
    // El mapa se crea una sola vez; el marcador se actualiza en el efecto siguiente.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (!props.value) {
      markerRef.current?.remove();
      markerRef.current = null;
      return;
    }
    const point = L.latLng(props.value.lat, props.value.lng);
    if (!markerRef.current) {
      markerRef.current = L.circleMarker(point, {
        radius: 8,
        color: "#68429a",
        fillColor: "#7a4fb0",
        fillOpacity: 0.9,
        weight: 2,
      })
        .bindTooltip("Ubicación marcada", { permanent: true, direction: "bottom", offset: [0, 8] })
        .addTo(map);
    } else {
      markerRef.current.setLatLng(point);
    }
    map.panTo(point);
    setTimeout(() => map.invalidateSize(), 50);
  }, [props.value?.lat, props.value?.lng]);

  return (
    <div
      ref={divRef}
      style={{
        height: props.height ?? 280,
        width: "100%",
        borderRadius: "var(--mantine-radius-md)",
        overflow: "hidden",
        border: "1px solid var(--mantine-color-default-border)",
        zIndex: 0,
        cursor: "crosshair",
      }}
    />
  );
}
