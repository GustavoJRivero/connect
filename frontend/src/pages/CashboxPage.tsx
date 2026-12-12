import React, { useCallback, useEffect, useState } from "react";
import {
  ActionIcon,
  Alert,
  Anchor,
  Card,
  Grid,
  Group,
  NumberInput,
  Pagination,
  Progress,
  SegmentedControl,
  SimpleGrid,
  Skeleton,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconCheck, IconPhoto, IconRefresh, IconTrash, IconX } from "@tabler/icons-react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useCan, useMe } from "../auth";
import { ConfirmDialog, ConfirmState } from "../components/ConfirmDialog";
import {
  CashCategoriesConfigModal,
  CloseModal,
  ExpenseModal,
  FulfillExpenseModal,
  IncomeModal,
  ReceiptModal,
  RejectModal,
  type CashCategory,
} from "../components/CashboxModals";
import { fmtDate, fmtDateTime } from "../datetime";
import { fmtMoney, formatApiError, paymentMethodLabel, todayISO } from "../format";
import { notifySuccess } from "../notify";
import PaymentsPage from "./PaymentsPage";
import { Button, MutedBadge, BadgeTone } from "../ui";

type Range = "today" | "week" | "month" | "custom";

type Summary = {
  from: string;
  to: string;
  cash: { payments: string; manual_incomes: string; incomes: string; expenses: string; to_render: string };
  by_method: { method: string; payments: string; manual_incomes: string; incomes: string; expenses: string }[];
  pending: { count: number; total: string };
  closes: { id: number; from_date: string; to_date: string; status: string }[];
};

type CloseRow = {
  id: number;
  created_at: string;
  from_date: string;
  to_date: string;
  to_render: string;
  counted_amount: string;
  difference: string;
  note: string | null;
  status: "PENDING" | "APPROVED" | "REJECTED";
  created_by: { username: string } | null;
  decided_by: { username: string } | null;
  decided_at: string | null;
  decision_note: string | null;
  current_to_render: string | null;
  changed_since: boolean;
};

type Movement = {
  kind: "PAYMENT" | "MANUAL_INCOME" | "EXPENSE";
  id: number;
  date: string;
  type: "INCOME" | "EXPENSE";
  amount: string;
  method: string;
  description: string;
  client_id: number | null;
  user: string | null;
  status: string | null;
};

type ExpenseRow = {
  id: number;
  spent_at: string;
  created_at: string;
  amount: string;
  detail: string;
  payment_method: string;
  category_id?: number | null;
  category?: CashCategory | null;
  cost_type?: "CF" | "CV" | null;
  recurring_id?: number | null;
  amount_pending?: boolean;
  default_amount?: string | null;
  receipt_kind: "INVOICE" | "OTHER";
  invoice_number: string | null;
  invoice_type: string | null;
  iva_amount: string | null;
  iva_withholding?: string | null;
  iibb_perception?: string | null;
  issuer_cuit_formatted: string | null;
  has_receipt_image: boolean;
  status: "APPROVED" | "PENDING" | "REJECTED";
  over_limit: boolean;
  created_by: { username: string } | null;
  decided_by: { username: string } | null;
  decision_note: string | null;
};

type CashConfig = { daily_expense_limit: string; limit_enabled: boolean; spent_today: string };

function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dow = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7; // lunes = 0
  return addDays(iso, -dow);
}

function rangeDates(range: Range, customFrom: string, customTo: string): { from: string; to: string } {
  const today = todayISO();
  if (range === "today") return { from: today, to: today };
  if (range === "week") return { from: mondayOf(today), to: today };
  if (range === "month") return { from: `${today.slice(0, 7)}-01`, to: today };
  return { from: customFrom || today, to: customTo || today };
}

function expenseStatusTone(status: string): BadgeTone {
  if (status === "APPROVED") return "green";
  if (status === "PENDING") return "orange";
  if (status === "REJECTED") return "red";
  return "gray";
}

function expenseStatusLabel(status: string): string {
  if (status === "APPROVED") return "Aprobado";
  if (status === "PENDING") return "Pendiente";
  if (status === "REJECTED") return "Rechazado";
  return status;
}

// ───────────────────────────── Rendición ─────────────────────────────

function RendicionTab(props: { canEdit: boolean; canDelete: boolean; isAdmin: boolean; onClosed: () => void }) {
  const [range, setRange] = useState<Range>("today");
  const [customFrom, setCustomFrom] = useState(todayISO());
  const [customTo, setCustomTo] = useState(todayISO());
  const [cashOnly, setCashOnly] = useState(true);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [rows, setRows] = useState<Movement[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showIncome, setShowIncome] = useState(false);
  const [showClose, setShowClose] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmState>(null);

  const { from, to } = rangeDates(range, customFrom, customTo);

  const reload = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const [s, m] = await Promise.all([
        api.getCashboxSummary(from, to),
        api.getCashboxMovements(from, to, cashOnly),
      ]);
      setSummary(s as Summary);
      setRows(((m as { items?: Movement[] })?.items ?? []) as Movement[]);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }, [from, to, cashOnly]);

  useEffect(() => {
    reload();
  }, [reload]);

  const others = (summary?.by_method ?? []).filter((m) => m.method !== "CASH");

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      <CloseModal
        open={showClose}
        from={from}
        to={to}
        expected={summary?.cash.to_render ?? "0"}
        isAdmin={props.isAdmin}
        onClose={() => setShowClose(false)}
        onSaved={() => {
          setShowClose(false);
          reload();
          props.onClosed();
        }}
      />
      <IncomeModal
        open={showIncome}
        onClose={() => setShowIncome(false)}
        onSaved={() => {
          setShowIncome(false);
          reload();
        }}
      />

      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Stack gap="md">
          <Group justify="space-between" align="center" gap="sm">
            <SegmentedControl
              color="violet"
              value={range}
              onChange={(v) => setRange(v as Range)}
              data={[
                { value: "today", label: "Hoy" },
                { value: "week", label: "Esta semana" },
                { value: "month", label: "Este mes" },
                { value: "custom", label: "Otro" },
              ]}
            />
            <Group gap="xs" align="center" wrap="wrap">
              {props.canEdit ? (
                <Button variant="primaryLight" onClick={() => setShowIncome(true)}>
                  Ingreso manual
                </Button>
              ) : null}
              {props.canEdit ? (
                <Button
                  variant="primary"
                  disabled={
                    loading || !summary || summary.closes.length > 0 || summary.pending.count > 0 || to < from
                  }
                  onClick={() => setShowClose(true)}
                >
                  Rendir caja
                </Button>
              ) : null}
              <Tooltip label="Recargar">
                <ActionIcon size={30} variant="light" color="violet" onClick={reload} aria-label="Recargar">
                  <IconRefresh size={18} />
                </ActionIcon>
              </Tooltip>
            </Group>
          </Group>
          <Group gap="sm" align="flex-end">
            <TextInput
              label="Desde"
              type="date"
              value={from}
              disabled={range !== "custom"}
              onChange={(e) => setCustomFrom(e.currentTarget.value)}
            />
            <TextInput
              label="Hasta"
              type="date"
              value={to}
              disabled={range !== "custom"}
              onChange={(e) => setCustomTo(e.currentTarget.value)}
            />
          </Group>
        </Stack>
      </Card>

      <SimpleGrid cols={{ base: 1, sm: 3 }}>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">Ingresos en efectivo</Text>
          {loading || !summary ? (
            <Skeleton height={32} mt={6} />
          ) : (
            <>
              <Title order={3}>{fmtMoney(summary.cash.incomes)}</Title>
              <Text size="xs" c="dimmed">
                Cobros {fmtMoney(summary.cash.payments)} · Manuales {fmtMoney(summary.cash.manual_incomes)}
              </Text>
            </>
          )}
        </Card>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">Gastos en efectivo</Text>
          {loading || !summary ? (
            <Skeleton height={32} mt={6} />
          ) : (
            <>
              <Title order={3}>{fmtMoney(summary.cash.expenses)}</Title>
              <Text size="xs" c="dimmed">Solo gastos aprobados</Text>
            </>
          )}
        </Card>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">Efectivo a rendir</Text>
          {loading || !summary ? (
            <Skeleton height={32} mt={6} />
          ) : (
            <>
              <Title order={3} c="violet">{fmtMoney(summary.cash.to_render)}</Title>
              <Text size="xs" c="dimmed">Ingresos − gastos en efectivo</Text>
            </>
          )}
        </Card>
      </SimpleGrid>

      {summary && summary.closes.length > 0 ? (
        <Alert color="violet" variant="light" title="Período con rendición">
          {summary.closes.map((c) => (
            <Text size="sm" key={c.id}>
              Rendición #{c.id} ({fmtDate(c.from_date)} al {fmtDate(c.to_date)}):{" "}
              {c.status === "APPROVED" ? "aprobada" : "pendiente de aprobación"}. Para rendir de nuevo este período, un
              administrador debe reabrirla.
            </Text>
          ))}
        </Alert>
      ) : null}

      {summary && summary.pending.count > 0 ? (
        <Alert color="orange" variant="light" title="Gastos pendientes de aprobación">
          Hay {summary.pending.count} gasto(s) por {fmtMoney(summary.pending.total)} sin aprobar en este período. No
          están descontados de la rendición hasta que un administrador los apruebe. No se puede rendir con gastos
          pendientes.
        </Alert>
      ) : null}

      {others.length ? (
        <Card withBorder padding="lg" radius="md">
          <Title order={6} mb="xs">Otros medios de pago (no se rinden)</Title>
          <Table>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Medio</Table.Th>
                <Table.Th ta="right">Ingresos</Table.Th>
                <Table.Th ta="right">Gastos</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {others.map((m) => (
                <Table.Tr key={m.method}>
                  <Table.Td>{paymentMethodLabel(m.method)}</Table.Td>
                  <Table.Td ta="right">{fmtMoney(m.incomes)}</Table.Td>
                  <Table.Td ta="right">{fmtMoney(m.expenses)}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Group justify="space-between" mb="sm">
          <Title order={5}>Movimientos</Title>
          <Switch
            label="Solo efectivo"
            checked={cashOnly}
            onChange={(e) => setCashOnly(e.currentTarget.checked)}
          />
        </Group>
        <Table.ScrollContainer minWidth={720}>
          <Table highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Fecha</Table.Th>
                <Table.Th>Tipo</Table.Th>
                <Table.Th>Detalle</Table.Th>
                <Table.Th>Medio</Table.Th>
                <Table.Th>Usuario</Table.Th>
                <Table.Th ta="right">Monto</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {loading ? (
                Array.from({ length: 4 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: 7 }).map((__, j) => (
                      <Table.Td key={j}><Skeleton height={18} width="75%" /></Table.Td>
                    ))}
                  </Table.Tr>
                ))
              ) : rows.length ? (
                rows.map((r) => (
                  <Table.Tr key={`${r.kind}-${r.id}`}>
                    <Table.Td>{fmtDate(r.date)}</Table.Td>
                    <Table.Td>
                      {r.type === "INCOME" ? (
                        <MutedBadge tone="green" size="sm">{r.kind === "PAYMENT" ? "Cobro" : "Ingreso"}</MutedBadge>
                      ) : (
                        <MutedBadge tone={r.status === "PENDING" ? "orange" : "red"} size="sm">
                          {r.status === "PENDING" ? "Gasto (pendiente)" : "Gasto"}
                        </MutedBadge>
                      )}
                    </Table.Td>
                    <Table.Td>
                      {r.kind === "PAYMENT" && r.client_id ? (
                        <Anchor component={Link} to={`/clients/${r.client_id}`} size="sm">{r.description}</Anchor>
                      ) : (
                        <Text size="sm">{r.description}</Text>
                      )}
                    </Table.Td>
                    <Table.Td>{paymentMethodLabel(r.method)}</Table.Td>
                    <Table.Td>{r.user ?? "-"}</Table.Td>
                    <Table.Td ta="right" fw={600} c={r.type === "EXPENSE" ? "red" : undefined}>
                      {r.type === "EXPENSE" ? "−" : ""}{fmtMoney(r.amount)}
                    </Table.Td>
                    <Table.Td>
                      {r.kind === "MANUAL_INCOME" && props.canDelete ? (
                        <Tooltip label="Eliminar ingreso">
                          <ActionIcon
                            variant="subtle"
                            color="red"
                            aria-label="Eliminar ingreso"
                            onClick={() =>
                              setConfirm({
                                title: "Eliminar ingreso",
                                message: `Se eliminará el ingreso de ${fmtMoney(r.amount)}. Esta acción no se puede deshacer.`,
                                confirmLabel: "Eliminar",
                                danger: true,
                                onConfirm: async () => {
                                  try {
                                    await api.deleteManualIncome(r.id);
                                    notifySuccess("Ingreso eliminado.");
                                    await reload();
                                  } catch (e: unknown) {
                                    setError(formatApiError(e));
                                  }
                                },
                              })
                            }
                          >
                            <IconTrash size={18} />
                          </ActionIcon>
                        </Tooltip>
                      ) : null}
                    </Table.Td>
                  </Table.Tr>
                ))
              ) : (
                <Table.Tr>
                  <Table.Td colSpan={7} c="dimmed" py="xl" ta="center">
                    No hay movimientos en el período.
                  </Table.Td>
                </Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>
    </Stack>
  );
}

// ───────────────────────────── Gastos ─────────────────────────────

function GastosTab(props: { canEdit: boolean; canDelete: boolean; isAdmin: boolean }) {
  const [status, setStatus] = useState("");
  const [amountPendingOnly, setAmountPendingOnly] = useState(false);
  const [from, setFrom] = useState(`${todayISO().slice(0, 7)}-01`);
  const [to, setTo] = useState(todayISO());
  const [items, setItems] = useState<ExpenseRow[]>([]);
  const [total, setTotal] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [amountPendingCount, setAmountPendingCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [config, setConfig] = useState<CashConfig | null>(null);
  const [limitInput, setLimitInput] = useState<number | string>("");
  const [savingLimit, setSavingLimit] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfig, setShowConfig] = useState(false);
  const [fulfillRow, setFulfillRow] = useState<ExpenseRow | null>(null);
  const [receiptId, setReceiptId] = useState<number | null>(null);
  const [rejectId, setRejectId] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);

  const reload = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const [res, cfg] = await Promise.all([
        api.listExpenses({
          from,
          to,
          status: status || undefined,
          amount_pending: amountPendingOnly ? true : undefined,
          limit: pageSize,
          offset: (page - 1) * pageSize,
        }),
        api.getCashboxConfig(),
      ]);
      const r = res as {
        items: ExpenseRow[];
        total: number;
        pending_count: number;
        amount_pending_count?: number;
      };
      setItems(r.items ?? []);
      setTotal(Number(r.total ?? 0));
      setPendingCount(Number(r.pending_count ?? 0));
      setAmountPendingCount(Number(r.amount_pending_count ?? 0));
      const c = cfg as CashConfig;
      setConfig(c);
      setLimitInput(Number(c.daily_expense_limit));
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }, [from, to, status, amountPendingOnly, page]);

  useEffect(() => {
    setPage(1);
  }, [from, to, status, amountPendingOnly]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function saveLimit() {
    const n = typeof limitInput === "number" ? limitInput : Number(String(limitInput).replace(",", "."));
    if (!Number.isFinite(n) || n < 0) {
      setError("Ingresá un monto válido (0 desactiva el tope).");
      return;
    }
    setSavingLimit(true);
    try {
      await api.updateCashboxConfig(n.toFixed(2));
      notifySuccess("Tope diario actualizado.");
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSavingLimit(false);
    }
  }

  async function approve(id: number) {
    try {
      await api.approveExpense(id);
      notifySuccess("Gasto aprobado.");
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      <ExpenseModal
        open={showNew}
        onClose={() => setShowNew(false)}
        onSaved={() => {
          setShowNew(false);
          reload();
        }}
      />
      <CashCategoriesConfigModal
        open={showConfig}
        onClose={() => setShowConfig(false)}
        onChanged={() => reload()}
      />
      <FulfillExpenseModal
        expense={
          fulfillRow
            ? {
                id: fulfillRow.id,
                detail: fulfillRow.detail,
                spent_at: fulfillRow.spent_at,
                payment_method: fulfillRow.payment_method,
                category: fulfillRow.category,
                default_amount: fulfillRow.default_amount,
              }
            : null
        }
        onClose={() => setFulfillRow(null)}
        onSaved={() => {
          setFulfillRow(null);
          reload();
        }}
      />
      <ReceiptModal expenseId={receiptId} onClose={() => setReceiptId(null)} />
      <RejectModal
        expenseId={rejectId}
        onClose={() => setRejectId(null)}
        onDone={() => {
          setRejectId(null);
          reload();
        }}
      />

      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      {amountPendingCount > 0 ? (
        <Alert color="yellow" variant="light" title="Gastos fijos sin monto">
          <Group justify="space-between">
            <Text size="sm">
              Hay {amountPendingCount} gasto(s) fijo(s) del período esperando que cargues el monto.
            </Text>
            <Button
              variant="warning"
              onClick={() => {
                setAmountPendingOnly(true);
                setStatus("");
              }}
            >
              Ver pendientes
            </Button>
          </Group>
        </Alert>
      ) : null}

      {props.isAdmin && pendingCount > 0 ? (
        <Alert color="orange" variant="light" title="Gastos pendientes de aprobación">
          <Group justify="space-between">
            <Text size="sm">Hay {pendingCount} gasto(s) que superaron el tope diario y esperan tu decisión.</Text>
            <Button
              variant="warning"
              onClick={() => {
                setAmountPendingOnly(false);
                setStatus("PENDING");
              }}
            >
              Ver pendientes
            </Button>
          </Group>
        </Alert>
      ) : null}

      <Card withBorder padding="md" radius="md">
        <Group justify="space-between" mb="sm" wrap="wrap" gap="xs">
          <Title order={5}>Gastos</Title>
          <Group gap="xs">
            {props.isAdmin ? (
              <Button variant="default" onClick={() => setShowConfig(true)}>
                Configurar categorías
              </Button>
            ) : null}
            {props.canEdit ? (
              <Button variant="primaryLight" onClick={() => setShowNew(true)}>
                Registrar gasto
              </Button>
            ) : null}
            <Tooltip label="Recargar">
              <ActionIcon size={30} variant="light" color="violet" onClick={reload} aria-label="Recargar">
                <IconRefresh size={18} />
              </ActionIcon>
            </Tooltip>
          </Group>
        </Group>

        {(() => {
          const limit = config ? Number(config.daily_expense_limit) : 0;
          const spent = config ? Number(config.spent_today) : 0;
          const enabled = Boolean(config?.limit_enabled && limit > 0);
          const pct = enabled ? Math.min(100, Math.round((spent / limit) * 1000) / 10) : 0;
          const tone = !enabled ? "gray" : pct >= 100 ? "red" : pct >= 80 ? "yellow" : "teal";
          return (
            <Tooltip
              label="Si un operador supera el tope, el gasto queda pendiente de aprobación. Los admins no tienen tope."
              multiline
              w={280}
              withArrow
            >
              <Group gap="sm" wrap="wrap" align="center" mb="md">
                <Text size="xs" c="dimmed" fw={600} tt="uppercase" style={{ letterSpacing: "0.04em" }}>
                  Tope diario
                </Text>
                {!config ? (
                  <Skeleton height={18} width={160} />
                ) : (
                  <>
                    <MutedBadge tone={enabled ? "lilac" : "gray"} size="sm">
                      {enabled ? fmtMoney(config.daily_expense_limit) : "Sin tope"}
                    </MutedBadge>
                    <Text size="sm" fw={600}>
                      {fmtMoney(config.spent_today)}
                      <Text span size="xs" c="dimmed" fw={400}>
                        {" "}hoy
                      </Text>
                    </Text>
                    {enabled ? (
                      <Progress value={pct} color={tone} size="sm" radius="xl" w={120} />
                    ) : null}
                    {enabled ? (
                      <Text size="xs" c="dimmed">
                        {pct}%
                      </Text>
                    ) : null}
                  </>
                )}
                {props.isAdmin ? (
                  <Group gap={6} ml="auto" wrap="nowrap">
                    <NumberInput
                      aria-label="Nuevo tope"
                      placeholder="Nuevo tope"
                      prefix="$ "
                      thousandSeparator="."
                      decimalSeparator=","
                      decimalScale={2}
                      min={0}
                      hideControls
                      size="xs"
                      w={130}
                      value={limitInput}
                      onChange={setLimitInput}
                    />
                    <Button variant="primaryLight" loading={savingLimit} onClick={saveLimit}>
                      Guardar
                    </Button>
                  </Group>
                ) : null}
              </Group>
            </Tooltip>
          );
        })()}

        <Grid align="flex-end">
          <Grid.Col span={{ base: 12, md: 6 }}>
            <SegmentedControl
              fullWidth
              color="violet"
              value={amountPendingOnly ? "AMOUNT_PENDING" : status}
              onChange={(v) => {
                if (v === "AMOUNT_PENDING") {
                  setAmountPendingOnly(true);
                  setStatus("");
                } else {
                  setAmountPendingOnly(false);
                  setStatus(v);
                }
              }}
              data={[
                { value: "", label: "Todos" },
                { value: "AMOUNT_PENDING", label: "Sin monto" },
                { value: "PENDING", label: "Pendientes" },
                { value: "APPROVED", label: "Aprobados" },
                { value: "REJECTED", label: "Rechazados" },
              ]}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 6, md: 3 }}>
            <TextInput label="Desde" type="date" value={from} onChange={(e) => setFrom(e.currentTarget.value)} />
          </Grid.Col>
          <Grid.Col span={{ base: 6, md: 3 }}>
            <TextInput label="Hasta" type="date" value={to} onChange={(e) => setTo(e.currentTarget.value)} />
          </Grid.Col>
        </Grid>

        <Table.ScrollContainer minWidth={920} mt="md">
          <Table highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Fecha</Table.Th>
                <Table.Th>Detalle</Table.Th>
                <Table.Th>Categoría</Table.Th>
                <Table.Th>Comprobante</Table.Th>
                <Table.Th>Medio</Table.Th>
                <Table.Th ta="right">Monto</Table.Th>
                <Table.Th>Estado</Table.Th>
                <Table.Th>Cargó</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {loading ? (
                Array.from({ length: 4 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: 9 }).map((__, j) => (
                      <Table.Td key={j}><Skeleton height={18} width="75%" /></Table.Td>
                    ))}
                  </Table.Tr>
                ))
              ) : items.length ? (
                items.map((e) => (
                  <Table.Tr key={e.id}>
                    <Table.Td>{fmtDate(e.spent_at)}</Table.Td>
                    <Table.Td maw={240}>
                      <Text size="sm" lineClamp={2}>{e.detail}</Text>
                    </Table.Td>
                    <Table.Td>
                      {e.category ? (
                        <Text size="sm">
                          <Text span fw={600}>{e.category.cost_type}</Text> · {e.category.name}
                        </Text>
                      ) : e.cost_type ? (
                        <Text size="sm" c="dimmed">{e.cost_type}</Text>
                      ) : (
                        <Text size="sm" c="dimmed">-</Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      {e.amount_pending ? (
                        <Text size="sm" c="dimmed">Pendiente de monto</Text>
                      ) : e.receipt_kind === "INVOICE" ? (
                        <div>
                          <Text size="sm">Factura {e.invoice_type ?? ""} {e.invoice_number}</Text>
                          <Text size="xs" c="dimmed">
                            CUIT {e.issuer_cuit_formatted}
                            {e.invoice_type === "A" && e.iva_amount ? ` · IVA ${fmtMoney(e.iva_amount)}` : ""}
                            {e.iva_withholding ? ` · Ret. IVA ${fmtMoney(e.iva_withholding)}` : ""}
                            {e.iibb_perception ? ` · Perc. IIBB ${fmtMoney(e.iibb_perception)}` : ""}
                          </Text>
                        </div>
                      ) : e.has_receipt_image ? (
                        <Button variant="ghost" onClick={() => setReceiptId(e.id)}>
                          <IconPhoto size={16} style={{ marginRight: 6 }} /> Ver imagen
                        </Button>
                      ) : (
                        <Text size="sm" c="dimmed">-</Text>
                      )}
                    </Table.Td>
                    <Table.Td>{paymentMethodLabel(e.payment_method)}</Table.Td>
                    <Table.Td ta="right" fw={600}>
                      {e.amount_pending ? (
                        <Text size="sm" c="dimmed" fw={500}>Sin monto</Text>
                      ) : (
                        fmtMoney(e.amount)
                      )}
                    </Table.Td>
                    <Table.Td>
                      {e.amount_pending ? (
                        <MutedBadge tone="orange" size="sm">Cargar monto</MutedBadge>
                      ) : (
                        <>
                          <MutedBadge tone={expenseStatusTone(e.status)} size="sm">{expenseStatusLabel(e.status)}</MutedBadge>
                          {e.status === "REJECTED" && e.decision_note ? (
                            <Text size="xs" c="dimmed" mt={2}>{e.decision_note}</Text>
                          ) : null}
                          {e.decided_by ? (
                            <Text size="xs" c="dimmed">{e.decided_by.username}</Text>
                          ) : null}
                        </>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{e.created_by?.username ?? "-"}</Text>
                      <Text size="xs" c="dimmed">{fmtDateTime(e.created_at)}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4} wrap="nowrap">
                        {props.canEdit && e.amount_pending ? (
                          <Button variant="primaryLight" onClick={() => setFulfillRow(e)}>
                            Cargar monto
                          </Button>
                        ) : null}
                        {props.isAdmin && !e.amount_pending && e.status === "PENDING" ? (
                          <>
                            <Tooltip label="Aprobar">
                              <ActionIcon variant="light" color="teal" aria-label="Aprobar" onClick={() => approve(e.id)}>
                                <IconCheck size={18} />
                              </ActionIcon>
                            </Tooltip>
                            <Tooltip label="Rechazar">
                              <ActionIcon variant="light" color="red" aria-label="Rechazar" onClick={() => setRejectId(e.id)}>
                                <IconX size={18} />
                              </ActionIcon>
                            </Tooltip>
                          </>
                        ) : null}
                        {props.canDelete ? (
                          <Tooltip label="Eliminar">
                            <ActionIcon
                              variant="subtle"
                              color="red"
                              aria-label="Eliminar"
                              onClick={() =>
                                setConfirm({
                                  title: "Eliminar gasto",
                                  message: e.amount_pending
                                    ? `Se eliminará el pendiente «${e.detail}» de este mes.`
                                    : `Se eliminará el gasto de ${fmtMoney(e.amount)}${
                                        e.has_receipt_image ? " y su imagen" : ""
                                      }. Esta acción no se puede deshacer.`,
                                  confirmLabel: "Eliminar",
                                  danger: true,
                                  onConfirm: async () => {
                                    try {
                                      await api.deleteExpense(e.id);
                                      notifySuccess("Gasto eliminado.");
                                      await reload();
                                    } catch (err: unknown) {
                                      setError(formatApiError(err));
                                    }
                                  },
                                })
                              }
                            >
                              <IconTrash size={18} />
                            </ActionIcon>
                          </Tooltip>
                        ) : null}
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                ))
              ) : (
                <Table.Tr>
                  <Table.Td colSpan={9} c="dimmed" py="xl" ta="center">
                    No hay gastos en el período.
                  </Table.Td>
                </Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>

        <Group justify="space-between" mt="md">
          <Text size="sm" c="dimmed">{total} gasto(s)</Text>
          {totalPages > 1 ? <Pagination value={page} onChange={setPage} total={totalPages} color="violet" size="sm" /> : null}
        </Group>
      </Card>
    </Stack>
  );
}

// ───────────────────────────── Rendiciones (cierres) ─────────────────────────────

function closeStatusLabel(s: string): string {
  if (s === "APPROVED") return "Aprobada";
  if (s === "PENDING") return "Pendiente";
  return "Rechazada";
}

function ClosesTab(props: { isAdmin: boolean; refreshKey: number }) {
  const [status, setStatus] = useState("");
  const [items, setItems] = useState<CloseRow[]>([]);
  const [total, setTotal] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 25;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [rejectId, setRejectId] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);

  const reload = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const res = (await api.listCashCloses({
        status: status || undefined,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      })) as { items: CloseRow[]; total: number; pending_count: number };
      setItems(res.items ?? []);
      setTotal(Number(res.total ?? 0));
      setPendingCount(Number(res.pending_count ?? 0));
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }, [status, page]);

  useEffect(() => {
    setPage(1);
  }, [status]);

  useEffect(() => {
    reload();
  }, [reload, props.refreshKey]);

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      <RejectModal
        expenseId={rejectId}
        kind="close"
        onClose={() => setRejectId(null)}
        onDone={() => {
          setRejectId(null);
          reload();
        }}
      />

      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      {props.isAdmin && pendingCount > 0 ? (
        <Alert color="orange" variant="light" title="Rendiciones pendientes de aprobación">
          <Group justify="space-between">
            <Text size="sm">Hay {pendingCount} rendición(es) esperando tu decisión.</Text>
            <Button variant="warning" onClick={() => setStatus("PENDING")}>Ver pendientes</Button>
          </Group>
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Group justify="space-between" mb="md">
          <Title order={5}>Rendiciones de caja</Title>
          <Tooltip label="Recargar">
            <ActionIcon size={30} variant="light" color="violet" onClick={reload} aria-label="Recargar">
              <IconRefresh size={18} />
            </ActionIcon>
          </Tooltip>
        </Group>
        <SegmentedControl
          fullWidth
          color="violet"
          value={status}
          onChange={setStatus}
          data={[
            { value: "", label: "Todas" },
            { value: "PENDING", label: "Pendientes" },
            { value: "APPROVED", label: "Aprobadas" },
            { value: "REJECTED", label: "Rechazadas" },
          ]}
        />
        <Text size="xs" c="dimmed" mt="xs">
          Mientras una rendición está pendiente o aprobada, no se pueden cargar ni borrar gastos o ingresos manuales con
          fecha dentro de ese período.
        </Text>

        <Table.ScrollContainer minWidth={900} mt="md">
          <Table highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Período</Table.Th>
                <Table.Th ta="right">Esperado</Table.Th>
                <Table.Th ta="right">Entregado</Table.Th>
                <Table.Th ta="right">Diferencia</Table.Th>
                <Table.Th>Estado</Table.Th>
                <Table.Th>Presentó</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {loading ? (
                Array.from({ length: 4 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: 7 }).map((__, j) => (
                      <Table.Td key={j}><Skeleton height={18} width="75%" /></Table.Td>
                    ))}
                  </Table.Tr>
                ))
              ) : items.length ? (
                items.map((c) => {
                  const diff = Number(c.difference);
                  return (
                    <Table.Tr key={c.id}>
                      <Table.Td>
                        <Text size="sm" fw={500}>
                          {c.from_date === c.to_date
                            ? fmtDate(c.from_date)
                            : `${fmtDate(c.from_date)} al ${fmtDate(c.to_date)}`}
                        </Text>
                        <Text size="xs" c="dimmed">#{c.id}</Text>
                        {c.note ? <Text size="xs" c="dimmed" lineClamp={2}>{c.note}</Text> : null}
                      </Table.Td>
                      <Table.Td ta="right">
                        {fmtMoney(c.to_render)}
                        {c.changed_since ? (
                          <Tooltip label={`Cambió después de presentarla: ahora el sistema indica ${fmtMoney(c.current_to_render)}`}>
                            <Text size="xs" c="orange">Cambió desde entonces</Text>
                          </Tooltip>
                        ) : null}
                      </Table.Td>
                      <Table.Td ta="right" fw={600}>{fmtMoney(c.counted_amount)}</Table.Td>
                      <Table.Td ta="right" c={diff < 0 ? "red" : diff > 0 ? "orange" : "dimmed"}>
                        {Math.abs(diff) < 0.005 ? "Sin diferencia" : `${diff < 0 ? "Faltante" : "Sobrante"} ${fmtMoney(Math.abs(diff))}`}
                      </Table.Td>
                      <Table.Td>
                        <MutedBadge
                          tone={c.status === "APPROVED" ? "green" : c.status === "PENDING" ? "orange" : "red"}
                          size="sm"
                        >
                          {closeStatusLabel(c.status)}
                        </MutedBadge>
                        {c.decided_by ? <Text size="xs" c="dimmed">{c.decided_by.username}</Text> : null}
                        {c.status === "REJECTED" && c.decision_note ? (
                          <Text size="xs" c="dimmed">{c.decision_note}</Text>
                        ) : null}
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">{c.created_by?.username ?? "-"}</Text>
                        <Text size="xs" c="dimmed">{fmtDateTime(c.created_at)}</Text>
                      </Table.Td>
                      <Table.Td>
                        {props.isAdmin ? (
                          <Group gap={4} wrap="nowrap">
                            {c.status === "PENDING" ? (
                              <>
                                <Tooltip label="Aprobar">
                                  <ActionIcon
                                    variant="light"
                                    color="teal"
                                    aria-label="Aprobar"
                                    onClick={async () => {
                                      try {
                                        await api.approveCashClose(c.id);
                                        notifySuccess("Rendición aprobada.");
                                        await reload();
                                      } catch (e: unknown) {
                                        setError(formatApiError(e));
                                      }
                                    }}
                                  >
                                    <IconCheck size={18} />
                                  </ActionIcon>
                                </Tooltip>
                                <Tooltip label="Rechazar">
                                  <ActionIcon variant="light" color="red" aria-label="Rechazar" onClick={() => setRejectId(c.id)}>
                                    <IconX size={18} />
                                  </ActionIcon>
                                </Tooltip>
                              </>
                            ) : null}
                            {c.status !== "REJECTED" ? (
                              <Tooltip label="Reabrir período">
                                <ActionIcon
                                  variant="subtle"
                                  color="red"
                                  aria-label="Reabrir"
                                  onClick={() =>
                                    setConfirm({
                                      title: "Reabrir rendición",
                                      message:
                                        "La rendición se elimina y el período vuelve a quedar habilitado para cargar o corregir movimientos. Después habrá que rendirlo de nuevo.",
                                      confirmLabel: "Reabrir",
                                      danger: true,
                                      onConfirm: async () => {
                                        try {
                                          await api.reopenCashClose(c.id);
                                          notifySuccess("Rendición reabierta.");
                                          await reload();
                                        } catch (e: unknown) {
                                          setError(formatApiError(e));
                                        }
                                      },
                                    })
                                  }
                                >
                                  <IconTrash size={18} />
                                </ActionIcon>
                              </Tooltip>
                            ) : null}
                          </Group>
                        ) : null}
                      </Table.Td>
                    </Table.Tr>
                  );
                })
              ) : (
                <Table.Tr>
                  <Table.Td colSpan={7} c="dimmed" py="xl" ta="center">
                    No hay rendiciones.
                  </Table.Td>
                </Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>

        <Group justify="space-between" mt="md">
          <Text size="sm" c="dimmed">{total} rendición(es)</Text>
          {totalPages > 1 ? <Pagination value={page} onChange={setPage} total={totalPages} color="violet" size="sm" /> : null}
        </Group>
      </Card>
    </Stack>
  );
}
// ───────────────────────────── Página ─────────────────────────────

export default function CashboxPage() {
  const can = useCan();
  const me = useMe();
  const [params, setParams] = useSearchParams();
  const canPayments = can("payments", "view");
  const canCash = can("cashbox", "view");
  const canEdit = can("cashbox", "edit");
  const canDelete = can("cashbox", "delete");
  const isAdmin = Boolean(me?.is_admin);
  const [refreshKey, setRefreshKey] = useState(0);

  const available = [
    ...(canPayments ? ["pagos"] : []),
    ...(canCash ? ["gastos", "rendicion", "cierres"] : []),
  ];
  const requested = params.get("tab") ?? "";
  const tab = available.includes(requested) ? requested : available[0] ?? "pagos";

  return (
    <Tabs
      value={tab}
      onChange={(v) => setParams(v ? { tab: v } : {}, { replace: true })}
      color="violet"
      keepMounted={false}
    >
      <Tabs.List mb="md">
        {canPayments ? <Tabs.Tab value="pagos">Pagos</Tabs.Tab> : null}
        {canCash ? <Tabs.Tab value="gastos">Gastos</Tabs.Tab> : null}
        {canCash ? <Tabs.Tab value="rendicion">Rendición</Tabs.Tab> : null}
        {canCash ? <Tabs.Tab value="cierres">Rendiciones</Tabs.Tab> : null}
      </Tabs.List>
      {canPayments ? (
        <Tabs.Panel value="pagos">
          <PaymentsPage />
        </Tabs.Panel>
      ) : null}
      {canCash ? (
        <>
          <Tabs.Panel value="gastos">
            <GastosTab canEdit={canEdit} canDelete={canDelete} isAdmin={isAdmin} />
          </Tabs.Panel>
          <Tabs.Panel value="rendicion">
            <RendicionTab
              canEdit={canEdit}
              canDelete={canDelete}
              isAdmin={isAdmin}
              onClosed={() => setRefreshKey((k) => k + 1)}
            />
          </Tabs.Panel>
          <Tabs.Panel value="cierres">
            <ClosesTab isAdmin={isAdmin} refreshKey={refreshKey} />
          </Tabs.Panel>
        </>
      ) : null}
    </Tabs>
  );
}