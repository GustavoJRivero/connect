import React, { useMemo, useState } from "react";
import { Alert, Group, Stack, Text } from "@mantine/core";
import { api } from "../api";
import { Button, Field } from "../ui";
import { formatApiError } from "../format";
import { CoverageMap } from "./CoverageMap";
import { LocationPickerMap } from "./LocationPickerMap";

export type CoveragePreview = {
  available: boolean;
  chosen_nap?: { ref?: string; name?: string; distance?: number | null; lat?: number; lng?: number } | null;
  fiber_meters?: number | null;
  location?: { lat: number; lng: number } | null;
  radius_meters?: number | null;
};

function parseLatLng(text: string): { lat: number; lng: number } | null {
  const raw = (text || "").trim();
  if (!raw || raw.includes("/") || raw.toLowerCase().includes("http")) return null;
  const parts = raw.replace(";", ",").split(",").map((p) => p.trim());
  if (parts.length !== 2) return null;
  const lat = Number(parts[0]);
  const lng = Number(parts[1]);
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
  return { lat, lng };
}

function formatLatLng(lat: number, lng: number): string {
  return `${lat.toFixed(6)},${lng.toFixed(6)}`;
}

/**
 * Campo de ubicación + botón "Verificar cobertura" + resultado con mapa.
 * Reutilizado en el alta de cliente (wizard) y en "Nueva conexión".
 */
export function CoverageCheck(props: {
  locationUrl: string;
  onLocationUrlChange: (v: string) => void;
  coverage: CoveragePreview | null;
  onCoverageChange: (c: CoveragePreview | null) => void;
  onError: (msg: string | null) => void;
}) {
  const [checking, setChecking] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);

  async function check(locationUrl = props.locationUrl) {
    const value = locationUrl.trim();
    if (!value) return;
    setChecking(true);
    props.onError(null);
    props.onCoverageChange(null);
    try {
      const res = (await api.previewCoverage({ location_url: value })) as CoveragePreview;
      props.onCoverageChange(res);
      setPickerOpen(false);
    } catch (e: unknown) {
      const err = e as { status?: number };
      if (err?.status === 503) props.onError("La API de mapas no está configurada (Configuración → Maps).");
      else props.onError(`Error consultando cobertura: ${formatApiError(e)}`);
    } finally {
      setChecking(false);
    }
  }

  function markOnMap(lat: number, lng: number) {
    const value = formatLatLng(lat, lng);
    props.onLocationUrlChange(value);
    props.onCoverageChange(null);
    void check(value);
  }

  const cov = props.coverage;
  const clientLoc = cov?.location && Number.isFinite(cov.location.lat) && Number.isFinite(cov.location.lng) ? cov.location : null;
  const picked = useMemo(
    () => clientLoc ?? parseLatLng(props.locationUrl),
    [clientLoc, props.locationUrl],
  );

  return (
    <Stack gap="xs">
      <Group align="flex-end" gap="xs" wrap="wrap">
        <div style={{ flex: 1, minWidth: 220 }}>
          <Field
            label="Ubicación en el mapa (link de Google Maps o lat,lng)"
            value={props.locationUrl}
            onChange={(v) => {
              props.onLocationUrlChange(v);
              props.onCoverageChange(null);
            }}
            placeholder="https://maps.app.goo.gl/... o -26.87,-60.23"
          />
        </div>
        <Button variant="info" disabled={!props.locationUrl} loading={checking} onClick={() => check()}>
          Verificar cobertura
        </Button>
      </Group>

      <Group gap="xs">
        <Button variant="primaryLight" onClick={() => setPickerOpen((open) => !open)}>
          {pickerOpen ? "Ocultar mapa" : "Marcar en el mapa"}
        </Button>
        <Text size="xs" c="dimmed">
          Abrí el mapa y hacé clic en el domicilio. También podés pegar el link.
        </Text>
      </Group>

      {pickerOpen ? (
        <LocationPickerMap value={picked} onPick={markOnMap} />
      ) : null}

      {cov ? (
        cov.available ? (
          <Alert color="green">
            Hay cobertura. NAP más cercano: <b>{cov.chosen_nap?.name ?? cov.chosen_nap?.ref ?? "?"}</b>
            {cov.chosen_nap?.distance != null ? <> a <b>{Math.round(Number(cov.chosen_nap.distance))} m</b></> : null}
            {cov.fiber_meters != null ? <> — fibra estimada: <b>{cov.fiber_meters} m</b></> : null}.
            Al guardar se reservará un puerto automáticamente.
          </Alert>
        ) : (
          <Alert color="orange">
            Sin cobertura en esa ubicación. Podés probar con otro link o guardar igual: la orden queda en
            Instalaciones → <b>Sin cobertura</b>.
          </Alert>
        )
      ) : null}

      {cov && clientLoc ? (
        <CoverageMap
          client={clientLoc}
          nap={
            cov.available && cov.chosen_nap && cov.chosen_nap.lat != null && cov.chosen_nap.lng != null
              ? { lat: cov.chosen_nap.lat, lng: cov.chosen_nap.lng, name: cov.chosen_nap.name, distance: cov.chosen_nap.distance }
              : null
          }
        />
      ) : null}
    </Stack>
  );
}
