import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { fmtDateTime } from "../datetime";
import { formatApiError } from "../format";
import { MutedBadge, jobStatusTone } from "../ui";
import {
  Alert,
  Card,
  Title,
  Text,
  Stack,
  Group,
  SimpleGrid,
  Paper,
  Loader,
  Center,
  Anchor,
  ActionIcon,
  Tooltip,
  ThemeIcon,
  Box,
} from "@mantine/core";
import { IconCalendarDue, IconCalendarEvent, IconRefresh, IconSettings, IconUserCheck } from "@tabler/icons-react";

interface BillingStatus {
  mode: string;
  global_day: number;
  due_days: number;
  billing_day_overrides?: number;
  period?: string;
  period_start?: string;
  period_end?: string;
  invoices_total?: number;
  invoices_x?: number;
  invoices_fiscal?: number;
  invoices_paid?: number;
  invoices_pending?: number;
  last_run: {
    id: number;
    billing_date: string;
    trigger: string;
    status: string;
    invoices_created: number;
    invoices_skipped: number;
    errors_count: number;
    created_at: string | null;
  } | null;
}

function InfoChip(props: {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  color?: string;
}) {
  return (
    <Group
      gap={10}
      wrap="nowrap"
      px={12}
      py={8}
      style={{
        borderRadius: 10,
        border: "1px solid var(--mantine-color-gray-2)",
        background: "var(--mantine-color-gray-0)",
        minWidth: 0,
      }}
    >
      <ThemeIcon size={30} radius="md" variant="light" color={props.color || "violet"}>
        {props.icon}
      </ThemeIcon>
      <Box style={{ minWidth: 0 }}>
        <Text size="xs" c="dimmed" lh={1.2}>
          {props.label}
        </Text>
        <Text size="sm" fw={600} lh={1.25} truncate>
          {props.value}
        </Text>
      </Box>
    </Group>
  );
}

function StatCard(props: { value: number; label: string; color: string }) {
  return (
    <Paper withBorder p="sm" radius="md" ta="center">
      <Text size="lg" fw={700} c={props.color} lh={1.1}>
        {props.value}
      </Text>
      <Text size="xs" c="dimmed">
        {props.label}
      </Text>
    </Paper>
  );
}

export function BillingStatusCard(props: { from: string; to: string }) {
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<BillingStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);

  async function loadStatus() {
    setStatusLoading(true);
    try {
      const res = await api.getBillingStatus({ from: props.from, to: props.to });
      setStatus(res as BillingStatus);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setStatusLoading(false);
    }
  }

  useEffect(() => {
    loadStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.from, props.to]);

  return (
    <Stack gap="md">
      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder padding="md" radius="md">
        <Group justify="space-between" mb="sm" wrap="nowrap">
          <Title order={5}>Estado de facturación</Title>
          <Group gap={6} wrap="nowrap">
            <Tooltip label="Automatización">
              <ActionIcon component={Link} to="/settings" size="md" variant="subtle" color="gray" aria-label="Configuración">
                <IconSettings size={18} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Actualizar">
              <ActionIcon size="md" variant="light" color="violet" onClick={loadStatus} aria-label="Actualizar">
                <IconRefresh size={18} />
              </ActionIcon>
            </Tooltip>
          </Group>
        </Group>

        {statusLoading ? (
          <Center py="sm">
            <Loader size="sm" />
          </Center>
        ) : status ? (
          <Stack gap="sm">
            <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs">
              <StatCard value={Number(status.invoices_x ?? 0)} label="Recibos" color="gray" />
              <StatCard value={Number(status.invoices_fiscal ?? 0)} label="Facturas" color="violet" />
              <StatCard value={Number(status.invoices_total ?? 0)} label="Total" color="indigo" />
              <StatCard value={Number(status.invoices_paid ?? 0)} label="Pagadas" color="teal" />
              <StatCard value={Number(status.invoices_pending ?? 0)} label="Pendientes" color="orange" />
            </SimpleGrid>

            <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="xs">
              <InfoChip
                icon={<IconCalendarEvent size={16} />}
                label="Día de facturación"
                value={`Día ${status.global_day}`}
              />
              <InfoChip
                icon={<IconUserCheck size={16} />}
                label="Día propio"
                value={
                  status.billing_day_overrides
                    ? `${status.billing_day_overrides} conexión${status.billing_day_overrides === 1 ? "" : "es"}`
                    : "Ninguna"
                }
                color="teal"
              />
              <InfoChip
                icon={<IconCalendarDue size={16} />}
                label="Vencimiento"
                value={`${status.due_days} días`}
                color="orange"
              />
            </SimpleGrid>

            {status.last_run ? (
              <Group
                justify="space-between"
                wrap="wrap"
                gap="xs"
                px={12}
                py={8}
                style={{
                  borderRadius: 10,
                  border: "1px solid var(--mantine-color-gray-2)",
                }}
              >
                <Group gap={8} wrap="wrap">
                  <Text size="xs" c="dimmed">
                    Última ejecución
                  </Text>
                  <MutedBadge size="sm" tone={jobStatusTone(status.last_run.status)}>
                    {status.last_run.status}
                  </MutedBadge>
                  <MutedBadge size="sm" tone="gray">
                    {status.last_run.trigger}
                  </MutedBadge>
                  <Text size="xs">
                    {status.last_run.invoices_created} creadas · {status.last_run.invoices_skipped} omitidas
                    {status.last_run.errors_count ? ` · ${status.last_run.errors_count} errores` : ""}
                  </Text>
                </Group>
                <Text size="xs" c="dimmed">
                  {status.last_run.created_at ? fmtDateTime(status.last_run.created_at) : "-"}
                </Text>
              </Group>
            ) : (
              <Text size="xs" c="dimmed">
                Sin ejecuciones registradas ·{" "}
                <Anchor component={Link} to="/settings" size="xs">
                  Automatización
                </Anchor>
              </Text>
            )}
          </Stack>
        ) : (
          <Text c="dimmed" size="sm">
            No se pudo cargar el estado.
          </Text>
        )}
      </Card>
    </Stack>
  );
}
