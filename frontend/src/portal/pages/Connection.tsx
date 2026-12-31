import React, { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import type { PortalOutletContext } from "../PortalShell";
import { Alert, Divider, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { Card, MutedBadge, connectionStatusTone } from "../../ui";
import { connectionStatusLabel, formatApiError } from "../../format";
import { portalApi } from "../api";
import { RouterPanel } from "../RouterPanel";

export function PortalConnection() {
  const { preview } = useOutletContext<PortalOutletContext>();
  const [items, setItems] = useState<any[]>(preview?.summary.connections ?? []);
  const [me, setMe] = useState<any>(preview?.profile ?? null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (preview) return;
    Promise.all([portalApi.connections(), portalApi.me()])
      .then(([conns, profile]) => {
        setItems(conns);
        setMe(profile);
      })
      .catch((e) => setError(formatApiError(e)));
  }, [preview]);

  if (error) return <Alert color="red">{error}</Alert>;

  return (
    <Stack gap="lg">
      <Title order={2} fw={700}>Tu internet</Title>
      {me ? (
        <Card title="Titular">
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm">
            <div>
              <Text size="sm" c="dimmed">Nombre</Text>
              <Text>{me.full_name}</Text>
            </div>
            <div>
              <Text size="sm" c="dimmed">{me.kind === "COMPANY" ? "CUIT" : "DNI"}</Text>
              <Text>{me.dni || me.cuit || "—"}</Text>
            </div>
            <div>
              <Text size="sm" c="dimmed">Teléfono</Text>
              <Text>{me.phone || "—"}</Text>
            </div>
            <div>
              <Text size="sm" c="dimmed">Email</Text>
              <Text>{me.email || "—"}</Text>
            </div>
            <div>
              <Text size="sm" c="dimmed">Dirección</Text>
              <Text>{me.address || "—"}</Text>
            </div>
          </SimpleGrid>
        </Card>
      ) : null}
      {!items.length ? <Text c="dimmed">No hay conexiones cargadas.</Text> : null}
      {items.map((c) => (
        <Card key={c.id} title={c.service_address ? `Conexión · ${c.service_address}` : "Conexión"}>
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm">
            <div>
              <Text size="sm" c="dimmed">Plan</Text>
              <MutedBadge tone="lilac" size="lg">{c.plan_profile || "—"}</MutedBadge>
            </div>
            <div>
              <Text size="sm" c="dimmed">Estado</Text>
              <MutedBadge tone={connectionStatusTone(c.status)} size="lg">{connectionStatusLabel(c.status)}</MutedBadge>
            </div>
            <div>
              <Text size="sm" c="dimmed">Domicilio del servicio</Text>
              <Text>{c.service_address || "—"}</Text>
            </div>
            <div>
              <Text size="sm" c="dimmed">Día de facturación</Text>
              <Text>{c.billing_day || "—"}</Text>
            </div>
          </SimpleGrid>
          {!preview && (
            <>
              <Divider my="lg" />
              <RouterPanel connectionId={c.id} />
            </>
          )}
        </Card>
      ))}
    </Stack>
  );
}
