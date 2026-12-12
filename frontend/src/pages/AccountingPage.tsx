import React, { useCallback, useEffect, useState } from "react";
import {
  ActionIcon,
  Alert,
  Card,
  Group,
  Modal,
  NumberInput,
  SimpleGrid,
  Skeleton,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconChevronLeft, IconChevronRight, IconDownload, IconPencil, IconRefresh } from "@tabler/icons-react";
import { api } from "../api";
import { useCan } from "../auth";
import { IibbTab, pctLabel, type IibbSummary } from "../components/AccountingParams";
import { ArcaReconcile } from "../components/ArcaReconcile";
import { fmtDate } from "../datetime";
import { fmtMoney, formatApiError, todayISO } from "../format";
import { notifySuccess } from "../notify";
import { Button, MutedBadge } from "../ui";

type Totals = {
  net: string;
  iva: string;
  total: string;
  count: number;
  by_rate: { rate: string; net: string; iva: string }[];
  withholding?: string;
  iibb_perception?: string;
  no_credit_total?: string;
  missing_detail_count?: number;
  estimated_count?: number;
};

type SaleRow = {
  id: number | string;
  source?: string;
  date: string;
  type: string;
  number: string;
  counterparty: string;
  doc: string;
  rate: string;
  net: string;
  iva: string;
  total: string;
  estimated: boolean;
};

type PurchaseRow = {
  id: number | string;
  source?: string;
  date: string;
  type: string;
  number: string;
  counterparty: string;
  doc: string;
  rate: string;
  net: string | null;
  iva: string | null;
  withholding: string | null;
  iibb_perception: string | null;
  total: string;
  credit: boolean;
  missing_detail: boolean;
};

type VatMonth = {
  month: string;
  sales: { rows: SaleRow[]; totals: Totals };
  purchases: { rows: PurchaseRow[]; totals: Totals };
  balance: string;
};

type SummaryRow = {
  month: string;
  debit: string;
  credit: string;
  withholding: string;
  carry_in: string;
  carry_manual: boolean;
  carry_note: string | null;
  before_opening: boolean;
  payable: string;
  in_favor: string;
};

function currentMonth(): string {
  return todayISO().slice(0, 7);
}

function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const idx = y * 12 + (m - 1) + delta;
  return `${Math.floor(idx / 12)}-${String((idx % 12) + 1).padStart(2, "0")}`;
}

function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  const s = new Date(y, m - 1, 1).toLocaleDateString("es-AR", { month: "long", year: "numeric" });
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function rateLabel(rate: string): string {
  return rate ? `${rate.replace(".", ",")}%` : "-";
}

function CarryModal(props: { row: SummaryRow | null; onClose: () => void; onDone: () => void }) {
  const row = props.row;
  const [amount, setAmount] = useState<number | string>("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!row) return;
    setAmount(Number(row.carry_in));
    setNote(row.carry_note ?? "");
    setError(null);
  }, [row]);

  async function save(clear: boolean) {
    if (!row || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (clear) {
        await api.clearVatCarry(row.month);
        notifySuccess("Ajuste eliminado: el saldo vuelve a calcularse solo.");
      } else {
        const n = typeof amount === "number" ? amount : Number(String(amount).replace(",", "."));
        if (!Number.isFinite(n) || n < 0) {
          setError("Ingresá un monto válido (0 o más).");
          setBusy(false);
          return;
        }
        await api.setVatCarry(row.month, n.toFixed(2), note.trim());
        notifySuccess("Saldo a favor ajustado.");
      }
      props.onDone();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal opened={row != null} onClose={props.onClose} title={row ? `Saldo a favor que entra a ${monthLabel(row.month)}` : ""} size="md">
      {row ? (
        <Stack gap="md">
          {error ? <Alert color="red">{error}</Alert> : null}
          <Text size="sm">
            Indicá el saldo técnico de IVA a favor con el que arrancás este mes (por ejemplo, el de tu última
            declaración jurada). Reemplaza al arrastre calculado y no hace falta cargar los meses anteriores.
          </Text>
          <NumberInput
            label="Saldo a favor"
            prefix="$ "
            thousandSeparator="."
            decimalSeparator=","
            decimalScale={2}
            min={0}
            hideControls
            value={amount}
            onChange={setAmount}
          />
          <TextInput label="Nota (opcional)" maxLength={200} value={note} onChange={(e) => setNote(e.currentTarget.value)} />
          <Group justify="space-between">
            {row.carry_manual ? (
              <Button variant="dangerLight" loading={busy} onClick={() => save(true)}>
                Quitar ajuste
              </Button>
            ) : (
              <span />
            )}
            <Button variant="primary" loading={busy} onClick={() => save(false)}>
              Guardar
            </Button>
          </Group>
        </Stack>
      ) : null}
    </Modal>
  );
}

function Empty(props: { cols: number; text: string }) {
  return (
    <Table.Tr>
      <Table.Td colSpan={props.cols} c="dimmed" py="xl" ta="center">
        {props.text}
      </Table.Td>
    </Table.Tr>
  );
}

export default function AccountingPage() {
  const [month, setMonth] = useState(currentMonth());
  const [data, setData] = useState<VatMonth | null>(null);
  const [summary, setSummary] = useState<SummaryRow[]>([]);
  const [iibb, setIibb] = useState<IibbSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);
  const canEdit = useCan()("accounting", "edit");
  const [carryRow, setCarryRow] = useState<SummaryRow | null>(null);

  const reload = useCallback(async () => {
    if (!/^\d{4}-\d{2}$/.test(month)) return;
    setError(null);
    setLoading(true);
    try {
      const [d, s, ib] = await Promise.all([
        api.getVatMonth(month),
        api.getVatSummary(month, 12),
        api.getIibbSummary(month, 12),
      ]);
      setData(d as VatMonth);
      setIibb(ib as IibbSummary);
      setSummary(((s as { items?: SummaryRow[] })?.items ?? []) as SummaryRow[]);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }, [month]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function exportBook(book: "sales" | "purchases") {
    setExporting(book);
    try {
      await api.downloadVatBook(month, book);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setExporting(null);
    }
  }

  const current = summary.find((r) => r.month === month);
  const debit = Number(current?.debit ?? data?.sales.totals.iva ?? 0);
  const credit = Number(current?.credit ?? data?.purchases.totals.iva ?? 0);
  const payable = Number(current?.payable ?? 0);
  const inFavor = Number(current?.in_favor ?? 0);
  const carryIn = Number(current?.carry_in ?? 0);
  const withheld = Number(current?.withholding ?? 0);
  const iibbNow = iibb?.items.find((i) => i.month === month);

  const st = data?.sales.totals;
  const pt = data?.purchases.totals;

  return (
    <Stack gap="md">
      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Group justify="space-between" align="center" gap="sm">
          <Group gap="xs" align="center">
            <ActionIcon size={30} variant="light" color="violet" aria-label="Mes anterior" onClick={() => setMonth(shiftMonth(month, -1))}>
              <IconChevronLeft size={18} />
            </ActionIcon>
            <TextInput
              type="month"
              aria-label="Mes"
              value={month}
              max={currentMonth()}
              onChange={(e) => e.currentTarget.value && setMonth(e.currentTarget.value)}
            />
            <ActionIcon
              size={30}
              variant="light"
              color="violet"
              aria-label="Mes siguiente"
              disabled={month >= currentMonth()}
              onClick={() => setMonth(shiftMonth(month, 1))}
            >
              <IconChevronRight size={18} />
            </ActionIcon>
            <Title order={4} ml="xs">{monthLabel(month)}</Title>
          </Group>
          <Tooltip label="Recargar">
            <ActionIcon size={30} variant="light" color="violet" onClick={reload} aria-label="Recargar">
              <IconRefresh size={18} />
            </ActionIcon>
          </Tooltip>
        </Group>
      </Card>

      <CarryModal
        row={carryRow}
        onClose={() => setCarryRow(null)}
        onDone={() => {
          setCarryRow(null);
          reload();
        }}
      />

      <SimpleGrid cols={{ base: 1, sm: 2, lg: iibb?.enabled ? 4 : 3 }}>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">IVA ventas (débito fiscal)</Text>
          {loading ? <Skeleton height={32} mt={6} /> : <Title order={3}>{fmtMoney(debit)}</Title>}
          <Text size="xs" c="dimmed">{st ? `${st.count} factura(s) emitida(s)` : " "}</Text>
        </Card>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">IVA compras (crédito fiscal)</Text>
          {loading ? <Skeleton height={32} mt={6} /> : <Title order={3}>{fmtMoney(credit)}</Title>}
          <Text size="xs" c="dimmed">{pt ? `${pt.count} factura(s) de gastos` : " "}</Text>
        </Card>
        <Card withBorder padding="lg" radius="md">
          <Text size="sm" c="dimmed">{inFavor > 0 ? "Saldo a favor" : "IVA a pagar"}</Text>
          {loading ? (
            <Skeleton height={32} mt={6} />
          ) : (
            <Title order={3} c={inFavor > 0 ? "teal" : "violet"}>
              {fmtMoney(inFavor > 0 ? inFavor : payable)}
            </Title>
          )}
          <Text size="xs" c="dimmed">
            {[
              carryIn > 0 ? `Incluye ${fmtMoney(carryIn)} a favor del mes anterior` : null,
              withheld > 0 ? `Descuenta ${fmtMoney(withheld)} de retenciones` : null,
            ]
              .filter(Boolean)
              .join(" · ") || "Débito − crédito del mes"}
          </Text>
        </Card>
        {iibb?.enabled ? (
          <Card withBorder padding="lg" radius="md">
            <Text size="sm" c="dimmed">Ingresos Brutos ({iibb.jurisdiction})</Text>
            {loading ? <Skeleton height={32} mt={6} /> : <Title order={3}>{fmtMoney(iibbNow?.payable ?? 0)}</Title>}
            <Text size="xs" c="dimmed">
              {iibbNow
                ? [
                    `${pctLabel(iibb.rate)} sobre ${fmtMoney(iibbNow.base)} + ${pctLabel(iibb.surcharge_pct)} adicional`,
                    Number(iibbNow.perception) > 0 ? `− ${fmtMoney(iibbNow.perception)} de percepciones` : null,
                    Number(iibbNow.carry_in) > 0 ? `− ${fmtMoney(iibbNow.carry_in)} a favor anterior` : null,
                  ]
                    .filter(Boolean)
                    .join(" ")
                : " "}
            </Text>
          </Card>
        ) : null}
      </SimpleGrid>

      {pt && (pt.missing_detail_count ?? 0) > 0 ? (
        <Alert color="orange" variant="light" title="Facturas de gastos sin detalle de IVA">
          Hay {pt.missing_detail_count} factura(s) de gastos cargadas sin tipo ni desglose de IVA. No suman crédito
          fiscal hasta que se complete el detalle.
        </Alert>
      ) : null}
      {st && (st.estimated_count ?? 0) > 0 ? (
        <Alert color="yellow" variant="light" title="IVA estimado en algunas ventas">
          {st.estimated_count} factura(s) emitida(s) no tienen el desglose de IVA guardado: se estimó con su alícuota.
        </Alert>
      ) : null}

      <Tabs defaultValue="resumen" color="violet" keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="resumen">Saldo mensual</Tabs.Tab>
          <Tabs.Tab value="ventas">Libro IVA ventas</Tabs.Tab>
          <Tabs.Tab value="compras">Libro IVA compras</Tabs.Tab>
          <Tabs.Tab value="iibb">Ingresos Brutos</Tabs.Tab>
          <Tabs.Tab value="arca">Conciliación ARCA</Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="resumen">
          <Card withBorder padding="lg" radius="md">
            <Title order={5} mb="xs">Últimos 12 meses</Title>
            <Text size="xs" c="dimmed" mb="md">
              Saldo = débito − crédito − retenciones de IVA sufridas. Un saldo a favor se arrastra al mes siguiente; uno a pagar se considera presentado y pagado. Si recién
              empezás a usar el sistema, ajustá el saldo a favor del primer mes con el lápiz y no hace falta cargar
              los meses anteriores.
            </Text>
            <Table.ScrollContainer minWidth={800}>
              <Table highlightOnHover>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Mes</Table.Th>
                    <Table.Th ta="right">Débito (ventas)</Table.Th>
                    <Table.Th ta="right">Crédito (compras)</Table.Th>
                    <Table.Th ta="right">Retenciones</Table.Th>
                    <Table.Th ta="right">A favor anterior</Table.Th>
                    <Table.Th ta="right">A pagar</Table.Th>
                    <Table.Th ta="right">A favor</Table.Th>
                    <Table.Th />
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {loading ? (
                    Array.from({ length: 4 }).map((_, i) => (
                      <Table.Tr key={i}>
                        {Array.from({ length: 8 }).map((__, j) => (
                          <Table.Td key={j}><Skeleton height={18} width="70%" /></Table.Td>
                        ))}
                      </Table.Tr>
                    ))
                  ) : (
                    [...summary].reverse().map((r) => (
                      <Table.Tr
                        key={r.month}
                        bg={r.month === month ? "var(--mantine-color-violet-light)" : undefined}
                        style={{ cursor: "pointer", opacity: r.before_opening ? 0.5 : 1 }}
                        onClick={() => setMonth(r.month)}
                      >
                        <Table.Td>{monthLabel(r.month)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(r.debit)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(r.credit)}</Table.Td>
                        <Table.Td ta="right">{Number(r.withholding) > 0 ? fmtMoney(r.withholding) : "-"}</Table.Td>
                        <Table.Td ta="right" c="dimmed">
                          {Number(r.carry_in) > 0 ? fmtMoney(r.carry_in) : "-"}
                          {r.carry_manual ? (
                            <Tooltip label={r.carry_note ? `Ajustado a mano: ${r.carry_note}` : "Ajustado a mano"}>
                              <span>
                                {" "}
                                <MutedBadge tone="lilac" size="xs">ajustado</MutedBadge>
                              </span>
                            </Tooltip>
                          ) : null}
                        </Table.Td>
                        <Table.Td ta="right" fw={600}>{Number(r.payable) > 0 ? fmtMoney(r.payable) : "-"}</Table.Td>
                        <Table.Td ta="right" fw={600} c="teal">{Number(r.in_favor) > 0 ? fmtMoney(r.in_favor) : "-"}</Table.Td>
                        <Table.Td>
                          {canEdit ? (
                            <Tooltip label="Ajustar el saldo a favor que entra a este mes">
                              <ActionIcon
                                variant="subtle"
                                color="violet"
                                aria-label="Ajustar saldo anterior"
                                onClick={(ev) => {
                                  ev.stopPropagation();
                                  setCarryRow(r);
                                }}
                              >
                                <IconPencil size={16} />
                              </ActionIcon>
                            </Tooltip>
                          ) : null}
                        </Table.Td>
                      </Table.Tr>
                    ))
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Card>
        </Tabs.Panel>

        <Tabs.Panel value="ventas">
          <Card withBorder padding="lg" radius="md">
            <Group justify="space-between" mb="md">
              <Title order={5}>Ventas · {monthLabel(month)}</Title>
              <Button variant="primaryLight" loading={exporting === "sales"} onClick={() => exportBook("sales")}>
                <IconDownload size={16} style={{ marginRight: 6 }} /> Exportar CSV
              </Button>
            </Group>
            <Table.ScrollContainer minWidth={900}>
              <Table highlightOnHover>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Fecha</Table.Th>
                    <Table.Th>Comprobante</Table.Th>
                    <Table.Th>Cliente</Table.Th>
                    <Table.Th>CUIT/DNI</Table.Th>
                    <Table.Th ta="right">Alícuota</Table.Th>
                    <Table.Th ta="right">Neto gravado</Table.Th>
                    <Table.Th ta="right">IVA</Table.Th>
                    <Table.Th ta="right">Total</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {loading ? (
                    <Empty cols={8} text="Cargando..." />
                  ) : data && data.sales.rows.length ? (
                    <>
                      {data.sales.rows.map((r) => (
                        <Table.Tr key={r.id}>
                          <Table.Td>{fmtDate(r.date)}</Table.Td>
                          <Table.Td>
                            {r.type} {r.number}
                            {r.source === "ARCA" ? (
                              <>
                                {" "}
                                <MutedBadge tone="lilac" size="xs">ARCA</MutedBadge>
                              </>
                            ) : null}
                          </Table.Td>
                          <Table.Td>{r.counterparty}</Table.Td>
                          <Table.Td>{r.doc || "-"}</Table.Td>
                          <Table.Td ta="right">{r.rate === "mixto" ? "Mixto" : rateLabel(r.rate)}</Table.Td>
                          <Table.Td ta="right">{fmtMoney(r.net)}</Table.Td>
                          <Table.Td ta="right">
                            {fmtMoney(r.iva)}
                            {r.estimated ? (
                              <Tooltip label="Estimado: la factura no tiene el desglose guardado">
                                <span>
                                  {" "}
                                  <MutedBadge tone="yellow" size="xs">est.</MutedBadge>
                                </span>
                              </Tooltip>
                            ) : null}
                          </Table.Td>
                          <Table.Td ta="right" fw={600}>{fmtMoney(r.total)}</Table.Td>
                        </Table.Tr>
                      ))}
                      <Table.Tr fw={700}>
                        <Table.Td colSpan={5}>Total</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.sales.totals.net)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.sales.totals.iva)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.sales.totals.total)}</Table.Td>
                      </Table.Tr>
                    </>
                  ) : (
                    <Empty cols={8} text="No hay facturas emitidas en este mes." />
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {data && data.sales.totals.by_rate.length > 1 ? (
              <Text size="xs" c="dimmed" mt="sm">
                Por alícuota:{" "}
                {data.sales.totals.by_rate.map((b) => `${rateLabel(b.rate)} → IVA ${fmtMoney(b.iva)}`).join(" · ")}
              </Text>
            ) : null}
          </Card>
        </Tabs.Panel>

        <Tabs.Panel value="compras">
          <Card withBorder padding="lg" radius="md">
            <Group justify="space-between" mb="xs">
              <Title order={5}>Compras · {monthLabel(month)}</Title>
              <Button variant="primaryLight" loading={exporting === "purchases"} onClick={() => exportBook("purchases")}>
                <IconDownload size={16} style={{ marginRight: 6 }} /> Exportar CSV
              </Button>
            </Group>
            <Text size="xs" c="dimmed" mb="md">
              Gastos aprobados con factura, por fecha del comprobante. Solo las facturas A dan crédito fiscal.
            </Text>
            <Table.ScrollContainer minWidth={900}>
              <Table highlightOnHover>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Fecha</Table.Th>
                    <Table.Th>Comprobante</Table.Th>
                    <Table.Th>Detalle</Table.Th>
                    <Table.Th>CUIT emisor</Table.Th>
                    <Table.Th ta="right">Neto gravado</Table.Th>
                    <Table.Th ta="right">IVA</Table.Th>
                    <Table.Th ta="right">Retención IVA</Table.Th>
                    <Table.Th ta="right">Perc. IIBB</Table.Th>
                    <Table.Th ta="right">Total</Table.Th>
                    <Table.Th />
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {loading ? (
                    <Empty cols={10} text="Cargando..." />
                  ) : data && data.purchases.rows.length ? (
                    <>
                      {data.purchases.rows.map((r) => (
                        <Table.Tr key={r.id}>
                          <Table.Td>{fmtDate(r.date)}</Table.Td>
                          <Table.Td>
                            {r.type} {r.number}
                            {r.source === "ARCA" ? (
                              <>
                                {" "}
                                <MutedBadge tone="lilac" size="xs">ARCA</MutedBadge>
                              </>
                            ) : null}
                          </Table.Td>
                          <Table.Td maw={260}>
                            <Text size="sm" lineClamp={1}>{r.counterparty}</Text>
                          </Table.Td>
                          <Table.Td>{r.doc}</Table.Td>
                          <Table.Td ta="right">{r.net != null ? fmtMoney(r.net) : "-"}</Table.Td>
                          <Table.Td ta="right">{r.iva != null ? `${fmtMoney(r.iva)} (${rateLabel(r.rate)})` : "-"}</Table.Td>
                          <Table.Td ta="right">{r.withholding ? fmtMoney(r.withholding) : "-"}</Table.Td>
                          <Table.Td ta="right">{r.iibb_perception ? fmtMoney(r.iibb_perception) : "-"}</Table.Td>
                          <Table.Td ta="right" fw={600}>{fmtMoney(r.total)}</Table.Td>
                          <Table.Td>
                            {r.missing_detail ? (
                              <MutedBadge tone="orange" size="xs">Sin detalle de IVA</MutedBadge>
                            ) : !r.credit ? (
                              <MutedBadge tone="gray" size="xs">Sin crédito fiscal</MutedBadge>
                            ) : null}
                          </Table.Td>
                        </Table.Tr>
                      ))}
                      <Table.Tr fw={700}>
                        <Table.Td colSpan={4}>Total</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.purchases.totals.net)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.purchases.totals.iva)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.purchases.totals.withholding ?? 0)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.purchases.totals.iibb_perception ?? 0)}</Table.Td>
                        <Table.Td ta="right">{fmtMoney(data.purchases.totals.total)}</Table.Td>
                        <Table.Td />
                      </Table.Tr>
                    </>
                  ) : (
                    <Empty cols={10} text="No hay facturas de gastos en este mes." />
                  )}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Card>
        </Tabs.Panel>
        <Tabs.Panel value="iibb">
          <IibbTab summary={iibb} month={month} loading={loading} canEdit={canEdit} onPick={setMonth} onChanged={reload} />
        </Tabs.Panel>
        <Tabs.Panel value="arca">
          <ArcaReconcile month={month} canEdit={canEdit} onChanged={reload} />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}
