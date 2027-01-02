import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Button, InvoiceStatusBadge, MutedBadge } from "../ui";
import { InvoiceModal } from "../components/InvoiceModal";
import { PaymentModal } from "../components/PaymentModal";
import { ConfirmDialog, ConfirmState } from "../components/ConfirmDialog";
import { ClientSelect } from "../components/ClientSelect";
import { useCan } from "../auth";
import { BillingStatusCard } from "./BillingPage";
import { formatApiError, fmtMoney, todayISO } from "../format";
import { fmtDate } from "../datetime";
import { notifySuccess } from "../notify";
import {
  Table,
  Alert,
  Card,
  Title,
  Group,
  Anchor,
  Skeleton,
  Stack,
  ActionIcon,
  Tooltip,
  Grid,
  Pagination,
  Select,
  Text,
  TextInput,
  Checkbox,
  Modal,
  Divider,
  Loader,
  SegmentedControl,
} from "@mantine/core";
import { IconCash, IconCircleCheck, IconFileCheck, IconFileTypePdf, IconMail, IconRefresh, IconTrash } from "@tabler/icons-react";

type DateRange = "today" | "week" | "month" | "custom";

function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dow = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
  return addDays(iso, -dow);
}

function rangeDates(range: DateRange, customFrom: string, customTo: string): { from: string; to: string } {
  const today = todayISO();
  if (range === "today") return { from: today, to: today };
  if (range === "week") return { from: mondayOf(today), to: today };
  if (range === "month") return { from: `${today.slice(0, 7)}-01`, to: today };
  return { from: customFrom || today, to: customTo || today };
}

type InvoiceRow = {
  id: number;
  invoice_type?: string;
  point_of_sale?: number;
  cbte_number?: string;
  client_id: number;
  client_name?: string;
  connection_id?: number;
  total: string;
  paid_total?: string;
  due_date?: string;
  status: string;
  payment_status?: string;
  description?: string;
  notes?: string;
  converted_to_invoice_id?: number | null;
  cae?: string | null;
};

type ConvertPreviewGroup = {
  client_id: number;
  client_name: string;
  invoice_ids: number[];
  count: number;
  target_type?: string | null;
  iva_percent: string;
  net_amount: string;
  iva_amount: string;
  total: string;
  paid_total?: string;
  ok: boolean;
  error?: string | null;
};

type ConvertPreview = {
  groups: ConvertPreviewGroup[];
  totals: {
    clients: number;
    count: number;
    net_amount: string;
    iva_amount: string;
    total: string;
    iva_percent: string;
  };
  errors?: { invoice_id?: number; message?: string }[];
  convertible?: boolean;
};

const PAGE_SIZE = 25;

const TYPE_OPTIONS = [
  { value: "A", label: "Factura A" },
  { value: "B", label: "Factura B" },
  { value: "X", label: "Comprobante X" },
];

const STATUS_OPTIONS = [
  { value: "DRAFT", label: "Borrador" },
  { value: "UNPAID", label: "Pendiente de pago" },
  { value: "OVERDUE", label: "Vencida" },
  { value: "PAID", label: "Pagada" },
  { value: "VOID", label: "Anulada" },
];

function canSelectForConvert(x: InvoiceRow) {
  return (
    String(x.invoice_type || "").toUpperCase() === "X" &&
    ["ISSUED", "PAID"].includes(String(x.status || "").toUpperCase()) &&
    !x.converted_to_invoice_id
  );
}

export default function InvoicesPage() {
  const can = useCan();
  const canEdit = can("invoices", "edit");
  const canDelete = can("invoices", "delete");
  const canRegisterPayments = can("payments", "edit");
  const canViewBilling = can("billing", "view");
  const [items, setItems] = useState<InvoiceRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [paying, setPaying] = useState<InvoiceRow | null>(null);
  const [showNewInvoice, setShowNewInvoice] = useState(false);
  const [sendingEmail, setSendingEmail] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [filterClientId, setFilterClientId] = useState("");
  const [filterType, setFilterType] = useState<string | null>(null);
  const [filterStatus, setFilterStatus] = useState<string | null>(null);
  const [range, setRange] = useState<DateRange>("month");
  const [customFrom, setCustomFrom] = useState(todayISO());
  const [customTo, setCustomTo] = useState(todayISO());
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const { from, to } = rangeDates(range, customFrom, customTo);
  const [selected, setSelected] = useState<Map<number, InvoiceRow>>(new Map());
  const [convertOpen, setConvertOpen] = useState(false);
  const [convertLoading, setConvertLoading] = useState(false);
  const [convertEnqueueing, setConvertEnqueueing] = useState(false);
  const [convertPreview, setConvertPreview] = useState<ConvertPreview | null>(null);
  const [convertError, setConvertError] = useState<string | null>(null);

  async function reload() {
    setError(null);
    setLoading(true);
    try {
      const res = (await api.listInvoicesPage({
        client_id: filterClientId ? Number(filterClientId) : undefined,
        invoice_type: filterType || undefined,
        status: filterStatus || undefined,
        from,
        to,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      })) as { items: InvoiceRow[]; total: number };
      setItems(Array.isArray(res?.items) ? res.items : []);
      setTotal(res?.total ?? 0);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterClientId, filterType, filterStatus, from, to, page]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  useEffect(() => {
    if (!loading && page > totalPages) setPage(totalPages);
  }, [loading, page, totalPages]);

  function withPageReset<T>(setter: (v: T) => void) {
    return (v: T) => {
      setter(v);
      setPage(1);
      setSelected(new Map());
    };
  }

  const rangeStart = total ? (page - 1) * PAGE_SIZE + 1 : 0;
  const rangeEnd = Math.min(total, (page - 1) * PAGE_SIZE + items.length);
  const hasFilters = !!(filterClientId || filterType || filterStatus);

  const selectableOnPage = useMemo(() => items.filter(canSelectForConvert), [items]);
  const pageAllSelected = selectableOnPage.length > 0 && selectableOnPage.every((x) => selected.has(x.id));
  const pageSomeSelected = selectableOnPage.some((x) => selected.has(x.id));
  const selectedList = Array.from(selected.values());
  const selectedIds = selectedList.map((x) => x.id);

  function toggleOne(x: InvoiceRow) {
    if (!canSelectForConvert(x)) return;
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(x.id)) next.delete(x.id);
      else next.set(x.id, x);
      return next;
    });
  }

  function togglePage() {
    setSelected((prev) => {
      const next = new Map(prev);
      if (pageAllSelected) selectableOnPage.forEach((x) => next.delete(x.id));
      else selectableOnPage.forEach((x) => next.set(x.id, x));
      return next;
    });
  }

  async function openConvertModal() {
    if (!selectedIds.length) return;
    setConvertOpen(true);
    setConvertError(null);
    setConvertPreview(null);
    setConvertLoading(true);
    try {
      const res = (await api.previewConvertXToB(selectedIds)) as ConvertPreview;
      setConvertPreview(res);
    } catch (e: unknown) {
      setConvertError(formatApiError(e));
    } finally {
      setConvertLoading(false);
    }
  }

  async function enqueueConvert() {
    if (!selectedIds.length || convertEnqueueing) return;
    setConvertEnqueueing(true);
    setConvertError(null);
    try {
      const res = (await api.enqueueConvertXToB(selectedIds, true)) as {
        job_id: number;
        invoice_ids?: number[];
      };
      notifySuccess(
        `Lote encolado (job #${res.job_id}): ${(res.invoice_ids || selectedIds).length} recibo(s) X → factura fiscal (mismo comprobante).`
      );
      setConvertOpen(false);
      setSelected(new Map());
      await reload();
    } catch (e: unknown) {
      setConvertError(formatApiError(e));
    } finally {
      setConvertEnqueueing(false);
    }
  }

  function canConfirmDraftX(x: InvoiceRow) {
    return String(x.status || "").toUpperCase() === "DRAFT" && String(x.invoice_type || "").toUpperCase() === "X";
  }

  function canEmitFiscal(x: InvoiceRow) {
    const status = String(x.status || "").toUpperCase();
    const type = String(x.invoice_type || "").toUpperCase();
    if (status === "DRAFT" && (type === "A" || type === "B")) return true;
    if (
      type === "X" &&
      (status === "ISSUED" || status === "PAID") &&
      !x.converted_to_invoice_id
    ) {
      return true;
    }
    if (
      (type === "A" || type === "B") &&
      (status === "ISSUED" || status === "PAID") &&
      !x.cae &&
      !x.cbte_number
    ) {
      return true;
    }
    return false;
  }

  async function issue(id: number, invoiceType?: string, status?: string) {
    setError(null);
    try {
      await api.issueInvoice(id);
      const type = String(invoiceType || "").toUpperCase();
      const st = String(status || "").toUpperCase();
      notifySuccess(
        type === "X" && st === "DRAFT"
          ? `Recibo #${id} confirmado.`
          : type === "X"
            ? `Comprobante #${id} pasado a factura fiscal.`
            : `Factura #${id} emitida.`,
      );
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  function removeInvoice(id: number) {
    setConfirm({
      title: `Eliminar factura #${id}`,
      message: "La factura se dará de baja (baja lógica). Solo es posible si no tiene pagos registrados.",
      confirmLabel: "Eliminar factura",
      danger: true,
      onConfirm: async () => {
        setError(null);
        try {
          await api.deleteInvoice(id);
          if (paying?.id === id) setPaying(null);
          setSelected((prev) => {
            const next = new Map(prev);
            next.delete(id);
            return next;
          });
          notifySuccess(`Factura #${id} eliminada.`);
          await reload();
        } catch (e: unknown) {
          setError(formatApiError(e));
        }
      },
    });
  }

  async function openPdf(id: number) {
    const tab = window.open("", "_blank");
    try {
      const url = await api.getInvoicePdfUrl(id);
      if (tab) tab.location.href = url;
      else window.open(url, "_blank");
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e: unknown) {
      tab?.close();
      setError(formatApiError(e));
    }
  }

  async function sendEmail(id: number) {
    setError(null);
    setSendingEmail(id);
    try {
      const res = (await api.sendInvoiceEmail(id)) as { ok: boolean; to: string; message: string };
      notifySuccess(res.message || `Enviada a ${res.to}`, "Email enviado");
    } catch (e: unknown) {
      setError(`Error enviando email: ${formatApiError(e)}`);
    } finally {
      setSendingEmail(null);
    }
  }

  const okGroups = (convertPreview?.groups || []).filter((g) => g.ok);
  const badGroups = (convertPreview?.groups || []).filter((g) => !g.ok);
  const canEnqueue = !!okGroups.length && !convertLoading;

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      <InvoiceModal
        open={showNewInvoice}
        onClose={() => setShowNewInvoice(false)}
        onSaved={async () => {
          setShowNewInvoice(false);
          await reload();
        }}
      />

      <PaymentModal
        open={!!paying}
        invoice={paying}
        onClose={() => setPaying(null)}
        onSaved={async () => {
          setPaying(null);
          notifySuccess("Pago registrado correctamente.");
          await reload();
        }}
      />

      <Modal
        opened={convertOpen}
        onClose={() => !convertEnqueueing && setConvertOpen(false)}
        title="Convertir a factura fiscal"
        size="lg"
      >
        <Stack gap="md">
          {convertError ? (
            <Alert color="red" title="Error" withCloseButton onClose={() => setConvertError(null)}>
              {convertError}
            </Alert>
          ) : null}
          {convertLoading ? (
            <Group justify="center" py="xl">
              <Loader size="sm" />
              <Text size="sm" c="dimmed">Calculando totales…</Text>
            </Group>
          ) : convertPreview ? (
            <>
              <Text size="xs" c="dimmed">
                {selectedIds.length} {selectedIds.length === 1 ? "recibo seleccionado" : "recibos seleccionados"}.
                Se mantiene el mismo comprobante (id, concepto y pagos); solo pasa de recibo X a Factura A o B según el cliente.
              </Text>

              {okGroups.length ? (
                <Table.ScrollContainer minWidth={520}>
                  <Table striped highlightOnHover fz="sm">
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>Cliente</Table.Th>
                        <Table.Th>Pasa a</Table.Th>
                        <Table.Th>Recibos</Table.Th>
                        <Table.Th>Neto</Table.Th>
                        <Table.Th>IVA {convertPreview.totals.iva_percent}%</Table.Th>
                        <Table.Th>Total</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {okGroups.map((g) => (
                        <Table.Tr key={g.client_id}>
                          <Table.Td>{g.client_name}</Table.Td>
                          <Table.Td>Factura {g.target_type || "?"}</Table.Td>
                          <Table.Td>{g.count}</Table.Td>
                          <Table.Td>{fmtMoney(g.net_amount)}</Table.Td>
                          <Table.Td>{fmtMoney(g.iva_amount)}</Table.Td>
                          <Table.Td fw={600}>{fmtMoney(g.total)}</Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
              ) : (
                <Alert color="yellow">Ningún comprobante de la selección se puede convertir a factura fiscal.</Alert>
              )}

              {badGroups.length ? (
                <Alert color="orange" title="No convertibles">
                  <Stack gap="sm">
                    {badGroups.map((g) => (
                      <div key={g.client_id}>
                        <Text size="sm" fw={600}>{g.client_name}</Text>
                        <Text size="sm">{g.error || "No se puede convertir."}</Text>
                      </div>
                    ))}
                  </Stack>
                </Alert>
              ) : null}

              {(convertPreview.errors || []).length ? (
                <Alert color="gray" title="Omitidos">
                  <Stack gap={2}>
                    {(convertPreview.errors || []).slice(0, 8).map((e, i) => (
                      <Text key={i} size="xs">
                        {e.message || `Factura #${e.invoice_id}`}
                      </Text>
                    ))}
                  </Stack>
                </Alert>
              ) : null}

              <Divider />
              <Group justify="space-between" align="flex-end">
                <div>
                  <Text size="xs" c="dimmed">Total a convertir</Text>
                  <Text size="sm">Neto {fmtMoney(convertPreview.totals.net_amount)}</Text>
                  <Text size="sm">
                    IVA {convertPreview.totals.iva_percent}% {fmtMoney(convertPreview.totals.iva_amount)}
                  </Text>
                  <Text fw={700} size="lg">{fmtMoney(convertPreview.totals.total)}</Text>
                </div>
                <Group>
                  <Button variant="default" disabled={convertEnqueueing} onClick={() => setConvertOpen(false)}>
                    Cancelar
                  </Button>
                  <Button
                    variant="primary"
                    loading={convertEnqueueing}
                    disabled={!canEnqueue}
                    onClick={enqueueConvert}
                  >
                    Convertir
                  </Button>
                </Group>
              </Group>
            </>
          ) : null}
        </Stack>
      </Modal>

      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      {canViewBilling ? <BillingStatusCard from={from} to={to} /> : null}

      <Card withBorder padding="lg" radius="md">
        <Card.Section withBorder inheritPadding py="sm">
          <Group justify="space-between" align="center" gap="sm" wrap="wrap">
            <Title order={5}>Facturas</Title>
            <Group gap="xs" wrap="wrap">
              {canEdit && selectedIds.length > 0 ? (
                <Button variant="primary" onClick={openConvertModal}>
                  Convertir a fiscal ({selectedIds.length})
                </Button>
              ) : null}
              {canEdit ? (
                <Button
                  variant="primaryLight"
                  onClick={() => {
                    setShowNewInvoice(true);
                    setError(null);
                  }}
                >
                  Nueva factura
                </Button>
              ) : null}
              <Tooltip label="Recargar">
                <ActionIcon size={30} variant="light" color="violet" onClick={reload} aria-label="Recargar">
                  <IconRefresh size={18} />
                </ActionIcon>
              </Tooltip>
            </Group>
          </Group>
        </Card.Section>

        <Stack gap="md" mt="md">
          <Group justify="space-between" align="flex-end" gap="sm" wrap="wrap">
            <SegmentedControl
              color="violet"
              value={range}
              onChange={(v) => {
                setRange(v as DateRange);
                setPage(1);
                setSelected(new Map());
              }}
              data={[
                { value: "today", label: "Hoy" },
                { value: "week", label: "Esta semana" },
                { value: "month", label: "Este mes" },
                { value: "custom", label: "Otro" },
              ]}
            />
            <Group gap="sm" align="flex-end">
              <TextInput
                label="Desde"
                type="date"
                value={from}
                disabled={range !== "custom"}
                onChange={(e) => {
                  setCustomFrom(e.currentTarget.value);
                  setPage(1);
                  setSelected(new Map());
                }}
              />
              <TextInput
                label="Hasta"
                type="date"
                value={to}
                disabled={range !== "custom"}
                onChange={(e) => {
                  setCustomTo(e.currentTarget.value);
                  setPage(1);
                  setSelected(new Map());
                }}
              />
            </Group>
          </Group>

          <Grid>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <ClientSelect label="Filtrar por cliente" clearable value={filterClientId} onChange={withPageReset(setFilterClientId)} />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <Select
                label="Tipo"
                placeholder="Todos"
                data={TYPE_OPTIONS}
                value={filterType}
                onChange={withPageReset(setFilterType)}
                clearable
              />
            </Grid.Col>
            <Grid.Col span={{ base: 6, md: 3 }}>
              <Select
                label="Estado"
                placeholder="Todos"
                data={STATUS_OPTIONS}
                value={filterStatus}
                onChange={withPageReset(setFilterStatus)}
                clearable
              />
            </Grid.Col>
          </Grid>
        </Stack>

        {selectedIds.length > 0 ? (
          <Alert color="violet" mt="md" py="sm">
            <Group justify="space-between">
              <Text size="sm">{selectedIds.length} comprobante(s) X seleccionado(s)</Text>
              <Button variant="ghost" onClick={() => setSelected(new Map())}>
                Limpiar
              </Button>
            </Group>
          </Alert>
        ) : null}

        <Table.ScrollContainer minWidth={860} mt="md">
          <Table striped highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                {canEdit ? (
                  <Table.Th style={{ width: 36 }}>
                    <Checkbox
                      checked={pageAllSelected}
                      indeterminate={pageSomeSelected && !pageAllSelected}
                      onChange={togglePage}
                      disabled={!selectableOnPage.length}
                      aria-label="Seleccionar página"
                    />
                  </Table.Th>
                ) : null}
                <Table.Th>ID</Table.Th>
                <Table.Th>Tipo</Table.Th>
                <Table.Th>N°</Table.Th>
                <Table.Th>Cliente</Table.Th>
                <Table.Th>Concepto</Table.Th>
                <Table.Th>Total</Table.Th>
                <Table.Th>Pagado</Table.Th>
                <Table.Th>Vence</Table.Th>
                <Table.Th>Estado</Table.Th>
                <Table.Th>Acciones</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {loading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: canEdit ? 11 : 10 }).map((_, j) => (
                      <Table.Td key={j}>
                        <Skeleton height={20} width={j === (canEdit ? 10 : 9) ? 120 : "80%"} />
                      </Table.Td>
                    ))}
                  </Table.Tr>
                ))
              ) : items.length ? (
                items.map((x) => {
                  const selectable = canSelectForConvert(x);
                  return (
                    <Table.Tr key={x.id}>
                      {canEdit ? (
                        <Table.Td>
                          <Checkbox
                            checked={selected.has(x.id)}
                            disabled={!selectable}
                            onChange={() => toggleOne(x)}
                            aria-label={`Seleccionar factura #${x.id}`}
                          />
                        </Table.Td>
                      ) : null}
                      <Table.Td>#{x.id}</Table.Td>
                      <Table.Td>
                        <MutedBadge tone="gray" size="sm">
                          {String(x.status || "").toUpperCase() === "DRAFT" ? "X" : x.invoice_type}
                        </MutedBadge>
                      </Table.Td>
                      <Table.Td>
                        {x.cbte_number
                          ? `${String(x.point_of_sale ?? 0).padStart(5, "0")}-${String(x.cbte_number).padStart(8, "0")}`
                          : "-"}
                      </Table.Td>
                      <Table.Td>
                        <Anchor component={Link} to={`/clients/${x.client_id}`} size="sm">
                          {x.client_name || `#${x.client_id}`}
                        </Anchor>
                      </Table.Td>
                      <Table.Td style={{ maxWidth: 200 }}>
                        {x.description ? (
                          <Tooltip label={x.description} disabled={x.description.length <= 30}>
                            <span style={{ fontSize: "var(--mantine-font-size-sm)" }}>
                              {x.description.length > 30 ? x.description.slice(0, 30) + "..." : x.description}
                            </span>
                          </Tooltip>
                        ) : (
                          <span style={{ fontSize: "var(--mantine-font-size-sm)", color: "var(--mantine-color-dimmed)" }}>
                            Servicio
                          </span>
                        )}
                      </Table.Td>
                      <Table.Td fw={600}>{fmtMoney(x.total)}</Table.Td>
                      <Table.Td>{fmtMoney(x.paid_total ?? 0)}</Table.Td>
                      <Table.Td>{fmtDate(x.due_date) || "-"}</Table.Td>
                      <Table.Td>
                        <InvoiceStatusBadge status={x.payment_status ?? x.status} size="lg" />
                      </Table.Td>
                      <Table.Td>
                        <Group gap={4} wrap="nowrap">
                          {canEdit && canConfirmDraftX(x) ? (
                            <Tooltip label="Confirmar recibo">
                              <ActionIcon
                                variant="light"
                                color="blue"
                                onClick={() => issue(x.id, x.invoice_type, x.status)}
                                aria-label="Confirmar recibo"
                              >
                                <IconCircleCheck size={16} />
                              </ActionIcon>
                            </Tooltip>
                          ) : null}
                          {canEdit && canEmitFiscal(x) ? (
                            <Tooltip label="Emitir factura fiscal">
                              <ActionIcon
                                variant="light"
                                color="orange"
                                onClick={() => issue(x.id, x.invoice_type, x.status)}
                                aria-label="Emitir factura fiscal"
                              >
                                <IconFileCheck size={16} />
                              </ActionIcon>
                            </Tooltip>
                          ) : null}
                          <Tooltip label="Ver PDF">
                            <ActionIcon variant="light" color="violet" onClick={() => openPdf(x.id)} aria-label="Ver PDF">
                              <IconFileTypePdf size={16} />
                            </ActionIcon>
                          </Tooltip>
                          <Tooltip label="Enviar por email">
                            <ActionIcon
                              variant="light"
                              color="teal"
                              loading={sendingEmail === x.id}
                              onClick={() => sendEmail(x.id)}
                              aria-label="Enviar por email"
                            >
                              <IconMail size={16} />
                            </ActionIcon>
                          </Tooltip>
                          {canRegisterPayments && (x.status === "ISSUED" || x.status === "DRAFT") ? (
                            <Tooltip label="Registrar pago">
                              <ActionIcon variant="light" color="green" onClick={() => setPaying(x)} aria-label="Registrar pago">
                                <IconCash size={16} />
                              </ActionIcon>
                            </Tooltip>
                          ) : null}
                          {canDelete ? (
                            <Tooltip label="Eliminar">
                              <ActionIcon variant="light" color="red" onClick={() => removeInvoice(x.id)} aria-label="Eliminar">
                                <IconTrash size={16} />
                              </ActionIcon>
                            </Tooltip>
                          ) : null}
                        </Group>
                      </Table.Td>
                    </Table.Tr>
                  );
                })
              ) : (
                <Table.Tr>
                  <Table.Td colSpan={canEdit ? 11 : 10} c="dimmed" py="xl" ta="center">
                    {hasFilters ? "No hay facturas con esos filtros." : 'No hay facturas. Creá una con "Nueva factura".'}
                  </Table.Td>
                </Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>

        {total > 0 ? (
          <Group justify="space-between" mt="md">
            <Text size="sm" c="dimmed">
              {rangeStart}–{rangeEnd} de {total}
            </Text>
            {totalPages > 1 ? <Pagination total={totalPages} value={page} onChange={setPage} withEdges /> : null}
          </Group>
        ) : null}
      </Card>
    </Stack>
  );
}
