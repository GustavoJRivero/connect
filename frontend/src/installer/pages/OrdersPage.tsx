import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { fmtDateTime } from "../../datetime";
import { formatApiError } from "../../format";
import { MutedBadge, installationStatusTone } from "../../ui";
import { installerApi, InstallerOrder } from "../api";

const TABS = [
  { value: "RESERVADO", label: "Reservadas" },
  { value: "INSTALADA", label: "Cerradas" },
];

function statusLabel(status: string) {
  return TABS.find((tab) => tab.value === status)?.label ?? status;
}

export function OrdersPage() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<"RESERVADO" | "INSTALADA">("RESERVADO");
  const [items, setItems] = useState<InstallerOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setItems([]);
    installerApi
      .orders(status)
      .then((res) => {
        if (!alive) return;
        setItems(res.items || []);
        setError(null);
      })
      .catch((e) => {
        if (alive) setError(formatApiError(e));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [status]);

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>Órdenes</Title>
        <Text size="sm" c="dimmed">Las instalaciones que te asignaron.</Text>
      </div>
      <SegmentedControl
        fullWidth
        value={status}
        onChange={(value) => {
          setError(null);
          setStatus(value as "RESERVADO" | "INSTALADA");
        }}
        data={TABS}
        color="violet"
      />
      {error ? <Alert color="red" variant="light">{error}</Alert> : null}
      {loading ? (
        <Stack gap="sm">
          <div className="portal-skel" style={{ height: 96 }} />
          <div className="portal-skel" style={{ height: 96 }} />
        </Stack>
      ) : null}
      {!loading && items.length === 0 ? (
        <Text size="sm" c="dimmed">
          {status === "RESERVADO"
            ? "No tenés reservas pendientes. Cuando te asignen una, aparece acá."
            : "Todavía no cerraste ninguna orden."}
        </Text>
      ) : null}
      <Stack gap="sm">
        {items.map((order) => (
          <button
            key={order.id}
            type="button"
            className="portal-tile"
            onClick={() => navigate(`/ordenes/${order.id}`)}
            style={{ cursor: "pointer", width: "100%" }}
          >
            <Stack gap={4}>
              <div className="installer-name-row">
                <Text fw={600}>{order.client_name || `Orden #${order.id}`}</Text>
                <MutedBadge tone={installationStatusTone(order.status)}>{statusLabel(order.status)}</MutedBadge>
              </div>
              <Text size="sm" c="dimmed">{order.service_address || "Sin domicilio"}</Text>
              <Text size="xs" c="dimmed">
                {order.nap_name || "Sin NAP"}
                {order.plan_profile ? ` · ${order.plan_profile}` : ""}
                {status === "RESERVADO" && order.expires_at ? ` · vence ${fmtDateTime(order.expires_at)}` : ""}
              </Text>
            </Stack>
          </button>
        ))}
      </Stack>
    </Stack>
  );
}

