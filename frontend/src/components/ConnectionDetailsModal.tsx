import React, { useEffect, useMemo, useState } from "react";
import {
  ActionIcon,
  Alert,
  Divider,
  Group,
  Loader,
  Modal,
  Paper,
  ScrollArea,
  SimpleGrid,
  Text,
  ThemeIcon,
  Tooltip,
} from "@mantine/core";
import {
  IconCalendarDue,
  IconClock,
  IconLink,
  IconNetwork,
  IconPlugConnected,
  IconPlugConnectedX,
  IconRefresh,
  IconRouter,
  IconServer,
  IconWifi,
} from "@tabler/icons-react";
import { api } from "../api";
import { Button, MutedBadge, connectionStatusTone } from "../ui";
import { formatApiError, connectionStatusLabel } from "../format";
import { fmtDateTime } from "../datetime";
import { useCan } from "../auth";
import { OnuManagePanel, type OnuManageApi } from "./OnuManagePanel";

type MtStatus = {
  active?: boolean;
  assigned_ip?: string;
  uptime?: string;
  fetched_at?: string;
  unavailable_reason?: string;
};

function InfoTile(props: {
  icon: React.ReactNode;
  color: string;
  label: string;
  value: React.ReactNode;
  hint?: string;
}) {
  return (
    <Paper withBorder radius="md" p="md" h="100%">
      <Group gap="sm" wrap="nowrap" align="flex-start">
        <ThemeIcon variant="light" color={props.color} radius="md" size={40}>
          {props.icon}
        </ThemeIcon>
        <div style={{ minWidth: 0 }}>
          <Text size="xs" c="dimmed">{props.label}</Text>
          <Text fw={600} style={{ overflowWrap: "anywhere" }}>{props.value}</Text>
          {props.hint ? <Text size="xs" c="dimmed" mt={2}>{props.hint}</Text> : null}
        </div>
      </Group>
    </Paper>
  );
}

export function ConnectionDetailsModal(props: {
  open: boolean;
  connection: {
    id: number;
    pppoe_name?: string;
    plan_profile?: string;
    status?: string;
    server_name?: string;
    server_id?: number;
    ip?: string;
    pon_sn?: string;
    billing_day?: number | null;
    last_uptime?: string;
    last_connected_at?: string;
    last_disconnected_at?: string;
  } | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const conn = props.connection;
  const can = useCan();
  const canEdit = can("clients", "edit");
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<MtStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);

  const onuApi = useMemo<OnuManageApi>(
    () => ({
      onu: (id) => api.getConnectionOnu(id) as Promise<any>,
      onuWifi: (id) => api.getConnectionOnuWifi(id) as Promise<any>,
      setOnuWifi: (id, payload) => api.setConnectionOnuWifi(id, payload),
      rebootOnu: (id) => api.rebootConnectionOnu(id),
      onuHosts: (id) => api.getConnectionOnuHosts(id) as Promise<any>,
    }),
    [],
  );

  function loadMtStatus() {
    if (!conn?.id) return;
    setError(null);
    if (!conn.server_id) {
      setStatus({ active: false, unavailable_reason: "sin_servidor" });
      return;
    }
    setStatusLoading(true);
    api
      .getConnectionMtStatus(Number(conn.id))
      .then((v) => setStatus(v as MtStatus))
      .catch((e: unknown) => setError(formatApiError(e)))
      .finally(() => setStatusLoading(false));
  }

  useEffect(() => {
    if (!props.open) return;
    setStatus(null);
    loadMtStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.open, conn?.id, conn?.server_id]);

  const liveActive = !!status?.active;
  const liveColor = !conn?.server_id ? "gray" : statusLoading ? "gray" : liveActive ? "teal" : "red";
  const liveLabel = !conn?.server_id
    ? "Sin servidor"
    : statusLoading
      ? "Consultando…"
      : liveActive
        ? "En línea"
        : "Sin sesión";
  const liveHint = !conn?.server_id
    ? "Asigná un servidor para ver el estado en vivo"
    : statusLoading
      ? "Leyendo Mikrotik…"
      : liveActive
        ? `IP asignada ${status?.assigned_ip || "—"} · ${status?.uptime || "sin uptime"}`
        : "No hay sesión PPPoE activa en Mikrotik";

  return (
    <Modal opened={props.open} onClose={props.onClose} title={`Conexión #${conn?.id} — Detalles`} size="xl">
      <ScrollArea.Autosize mah="75vh" offsetScrollbars>
        {error ? (
          <Alert color="red" className="sc-error" title="Error" mb="md">
            {error}
          </Alert>
        ) : null}

        <Group justify="space-between" mb="sm" gap="xs">
          <Group gap="xs">
            <Text fw={600}>Estado de la conexión</Text>
            {conn?.plan_profile ? <MutedBadge tone="lilac" size="sm">{conn.plan_profile}</MutedBadge> : null}
            <MutedBadge tone={connectionStatusTone(conn?.status)} size="sm">{connectionStatusLabel(conn?.status)}</MutedBadge>
          </Group>
          <Tooltip label="Actualizar estado Mikrotik">
            <ActionIcon variant="subtle" color="gray" onClick={loadMtStatus} loading={statusLoading} aria-label="Actualizar estado">
              <IconRefresh size={18} />
            </ActionIcon>
          </Tooltip>
        </Group>

        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm" mb="sm">
          <InfoTile
            icon={statusLoading ? <Loader size={18} color="gray" /> : liveActive ? <IconPlugConnected size={22} /> : <IconPlugConnectedX size={22} />}
            color={liveColor}
            label="Sesión Mikrotik"
            value={liveLabel}
            hint={liveHint}
          />
          <InfoTile
            icon={<IconNetwork size={22} />}
            color="cyan"
            label="IP configurada"
            value={conn?.ip || "Dinámica / pool"}
            hint={status?.assigned_ip && conn?.ip !== status.assigned_ip ? `En vivo: ${status.assigned_ip}` : "Se edita en Editar conexión"}
          />
          <InfoTile
            icon={<IconWifi size={22} />}
            color="violet"
            label="PPPoE"
            value={conn?.pppoe_name || "—"}
            hint={conn?.server_name || (conn?.server_id ? `Servidor #${conn.server_id}` : "Sin servidor")}
          />
          <InfoTile
            icon={<IconRouter size={22} />}
            color="grape"
            label="PON SN"
            value={conn?.pon_sn || "Sin ONU"}
            hint={conn?.last_uptime ? `Uptime registrado: ${conn.last_uptime}` : "Sin uptime registrado"}
          />
        </SimpleGrid>

        <Paper withBorder radius="md" p="md" mb="md">
          <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
            <Group gap="sm" wrap="nowrap" align="flex-start">
              <ThemeIcon variant="light" color="blue" radius="md" size={34}>
                <IconServer size={18} />
              </ThemeIcon>
              <div>
                <Text size="xs" c="dimmed">Servidor</Text>
                <Text size="sm" fw={600}>{conn?.server_name ?? (conn?.server_id ? `#${conn.server_id}` : "—")}</Text>
              </div>
            </Group>
            <Group gap="sm" wrap="nowrap" align="flex-start">
              <ThemeIcon variant="light" color="teal" radius="md" size={34}>
                <IconCalendarDue size={18} />
              </ThemeIcon>
              <div>
                <Text size="xs" c="dimmed">Cobranza</Text>
                <Text size="sm" fw={600}>
                  {conn?.billing_day != null ? `Día ${conn.billing_day} (propio)` : "Día global"}
                </Text>
              </div>
            </Group>
            <Group gap="sm" wrap="nowrap" align="flex-start">
              <ThemeIcon variant="light" color="orange" radius="md" size={34}>
                <IconClock size={18} />
              </ThemeIcon>
              <div>
                <Text size="xs" c="dimmed">Última actividad</Text>
                <Text size="sm" fw={600}>
                  {fmtDateTime(conn?.last_connected_at) || "—"}
                </Text>
                <Text size="xs" c="dimmed">
                  Desconexión: {fmtDateTime(conn?.last_disconnected_at) || "—"}
                </Text>
              </div>
            </Group>
          </SimpleGrid>
          {status?.fetched_at ? (
            <Text size="xs" c="dimmed" mt="sm">
              <IconLink size={12} style={{ verticalAlign: "middle", marginRight: 4 }} />
              Mikrotik actualizado: {fmtDateTime(status.fetched_at)}
            </Text>
          ) : null}
        </Paper>

        {conn?.id ? (
          <>
            <Divider my="md" label="Administración del equipo" labelPosition="center" />
            <OnuManagePanel
              connectionId={Number(conn.id)}
              api={onuApi}
              title="Equipo / ONU"
              wifiTitle="WiFi"
              readOnly={!canEdit}
              unavailableFallback="No hay ONU administrable para esta conexión (sin PON SN o no registrada en SmartOLT)."
              rebootConfirmText="El internet del cliente se va a cortar mientras el equipo se reinicia. Suele tardar entre 2 y 5 minutos en volver."
            />
          </>
        ) : null}

        <Group justify="flex-end" mt="md">
          <Button variant="default" onClick={props.onClose}>Cerrar</Button>
        </Group>
      </ScrollArea.Autosize>
    </Modal>
  );
}
