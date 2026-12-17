import React, { useEffect, useState } from "react";
import { Group, SegmentedControl, Select, Stack, Text, TextInput } from "@mantine/core";
import { api } from "../api";
import { MutedBadge } from "../ui";

type Pool = {
  cidr: string;
  valid: boolean;
  total: number;
  assigned: string[];
  reserved: string[];
  available: string[];
  next_available: string | null;
  truncated: boolean;
};

type PoolSummary = {
  valid: boolean;
  cidrs: string[];
  pools: Pool[];
  total: number;
  assigned_count: number;
  reserved_count: number;
  available_count: number;
  next_available: string | null;
};

export function IpPoolPicker(props: {
  serverId: number | null;
  /** IP que el usuario carga manualmente (estado externo). */
  ip: string;
  onChange: (ip: string) => void;
  mode: "auto" | "manual";
  onModeChange: (mode: "auto" | "manual") => void;
  /** Si está editando una conexión existente, ignoramos esa IP al calcular "tomadas". */
  excludeIp?: string;
  label?: string;
}) {
  const [summary, setSummary] = useState<PoolSummary | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!props.serverId) {
      setSummary(null);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .getServerPool(Number(props.serverId), 256)
      .then((res: unknown) => {
        if (!cancelled) setSummary(res as PoolSummary);
      })
      .catch(() => {
        if (!cancelled) setSummary(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [props.serverId]);

  // Al pasar a automática, limpia la IP manual del formulario.
  useEffect(() => {
    if (props.mode === "auto" && props.ip) props.onChange("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.mode]);

  const selectGroups = React.useMemo(() => {
    if (!summary?.valid) return [] as { group: string; items: { value: string; label: string }[] }[];
    return summary.pools
      .map((p) => {
        const items = p.available.map((ip) => ({ value: ip, label: ip }));
        const ownIps = [props.excludeIp, props.ip].filter(Boolean) as string[];
        for (const ip of ownIps) {
          if (!items.find((it) => it.value === ip) && p.assigned.includes(ip)) {
            items.push({ value: ip, label: `${ip} (actual)` });
          }
        }
        return { group: p.cidr, items };
      })
      .filter((g) => g.items.length > 0);
  }, [summary, props.ip, props.excludeIp]);

  const hasPool = !!summary?.valid;
  const totalAvailable = summary?.available_count ?? 0;

  function setMode(next: string) {
    const mode = next === "manual" ? "manual" : "auto";
    props.onModeChange(mode);
  }

  return (
    <Stack gap="xs" mt="sm">
      <Group justify="space-between" align="center" wrap="wrap">
        <Text size="sm" fw={500}>{props.label ?? "IP del cliente"}</Text>
        <SegmentedControl
          size="xs"
          value={props.mode}
          onChange={setMode}
          data={[
            { value: "auto", label: "Automática" },
            { value: "manual", label: "Manual" },
          ]}
        />
      </Group>

      {!props.serverId ? (
        <Text size="xs" c="dimmed">Seleccioná primero un servidor para ver el pool.</Text>
      ) : null}

      {props.mode === "auto" ? (
        <Stack gap={4}>
          {!props.serverId ? null : loading ? (
            <Text size="xs" c="dimmed">Cargando pool…</Text>
          ) : !hasPool ? (
            <Text size="xs" c="dimmed">Este server no tiene pools. Se creará el secret sin remote-address.</Text>
          ) : (
            <>
              <Group gap="xs" wrap="wrap">
                <MutedBadge tone={summary?.next_available ? "green" : "red"} size="sm">
                  {summary?.next_available ? `Se asignará ${summary.next_available}` : "Sin IPs libres"}
                </MutedBadge>
                <Text size="xs" c="dimmed">
                  ({summary?.assigned_count ?? 0} usadas / {summary?.total ?? 0} total / {totalAvailable} libres)
                </Text>
              </Group>
              <Group gap={4} wrap="wrap">
                {summary?.pools.map((p) => (
                  <MutedBadge key={p.cidr} tone="gray" size="xs">
                    {p.cidr}: {p.assigned.length}/{p.total}
                  </MutedBadge>
                ))}
              </Group>
            </>
          )}
        </Stack>
      ) : (
        <Stack gap="xs">
          {props.serverId && loading ? <Text size="xs" c="dimmed">Cargando IPs libres…</Text> : null}
          {props.serverId && !loading && hasPool && selectGroups.length > 0 ? (
            <Select
              label="Elegir IP libre"
              placeholder="Buscar / seleccionar"
              searchable
              clearable
              data={selectGroups}
              value={props.ip || null}
              onChange={(v) => props.onChange(v || "")}
              nothingFoundMessage={totalAvailable === 0 ? "Pools sin IPs libres" : "Sin coincidencias"}
            />
          ) : null}
          {!props.serverId || (!loading && !hasPool) ? (
            <Text size="xs" c="dimmed">Sin pool en el servidor: cargá la IP a mano.</Text>
          ) : null}
          <TextInput
            label={hasPool && selectGroups.length > 0 ? "…o tipearla manualmente" : "IP"}
            value={props.ip}
            onChange={(e) => props.onChange(e.currentTarget.value)}
            placeholder="ej: 10.0.0.50"
          />
        </Stack>
      )}
    </Stack>
  );
}
