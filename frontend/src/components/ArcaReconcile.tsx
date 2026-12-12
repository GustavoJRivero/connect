import React, { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Card,
  FileInput,
  Group,
  Modal,
  SegmentedControl,
  Skeleton,
  Stack,
  Table,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { IconFileImport } from "@tabler/icons-react";
import { api } from "../api";
import { fmtDate } from "../datetime";
import { fmtMoney, formatApiError } from "../format";
import { notifications } from "@mantine/notifications";
import { notifySuccess } from "../notify";
import { Button, MutedBadge } from "../ui";

type Direction = "RECEIVED" | "ISSUED";

type Row = {
  id: number;
  date: string;
  type_label: string | null;
  letter: string | null;
  number: string;
  name: string | null;
  doc_formatted: string;
  net: string;
  iva: string;
  total: string;
  ignored: boolean;
  state: "OK" | "DIFF" | "ARCA_ONLY" | "IGNORED";
  diffs: string[];
  match: {
    expense_id?: number;
    invoice_id?: number;
    detail?: string;
    client?: string | null;
    invoice_type?: string | null;
    amount?: string;
    total?: string;
    iva_amount?: string | null;
  } | null;
  suggestion: { invoice_type: string; net_amount: string | null; iva_rate: string | null; iva_amount: string | null } | null;
};

type Missing = {
  expense_id?: number;
  invoice_id?: number;
  date: string;
  number: string;
  invoice_type: string | null;
  doc_formatted?: string;
  detail?: string;
  client?: string;
  total: string;
};

type Reco = {
  imported_count: number;
  counts: { ok: number; diff: number; arca_only: number; ignored: number };
  rows: Row[];
  missing: Missing[];
};


function ImportModal(props: { open: boolean; direction: Direction; onClose: () => void; onDone: () => void }) {
  const [direction, setDirection] = useState<Direction>(props.direction);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ created: number; updated: number; from: string; to: string; errors: string[] } | null>(null);

  useEffect(() => {
    if (props.open) {
      setDirection(props.direction);
      setFile(null);
      setError(null);
      setResult(null);
    }
  }, [props.open, props.direction]);

  async function run() {
    if (!file || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = (await api.importArcaCsv(direction, file)) as NonNullable<typeof result>;
      setResult(res);
      notifySuccess(`Importados: ${res.created} nuevos, ${res.updated} actualizados.`);
      props.onDone();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal opened={props.open} onClose={props.onClose} title="Importar comprobantes de ARCA" size="lg">
      <Stack gap="md">
        {error ? <Alert color="red">{error}</Alert> : null}
        <Text size="sm">
          En ARCA entrá a <b>Mis Comprobantes</b>, elegí <b>Recibidos</b> o <b>Emitidos</b>, filtrá el período y usá{" "}
          <b>Exportar → CSV</b>. Podés volver a importar el mismo período: se actualizan los comprobantes sin
          duplicarlos.
        </Text>
        <SegmentedControl
          fullWidth
          color="violet"
          value={direction}
          onChange={(v) => setDirection(v as Direction)}
          data={[
            { value: "RECEIVED", label: "Recibidos (compras)" },
            { value: "ISSUED", label: "Emitidos (ventas)" },
          ]}
        />
        <FileInput
          label="Archivo CSV"
          placeholder="Elegir archivo exportado de ARCA"
          accept=".csv,.txt,text/csv"
          clearable
          value={file}
          onChange={setFile}
        />
        {result ? (
          <Alert color="teal" variant="light" title="Importación lista">
            {result.created} nuevos y {result.updated} actualizados (del {fmtDate(result.from)} al {fmtDate(result.to)}).
            {result.errors.length ? (
              <Text size="xs" mt={4}>
                Filas omitidas: {result.errors.join(" · ")}
              </Text>
            ) : null}
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="primary" loading={busy} disabled={!file} onClick={run}>
            Importar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

const STATE_UI: Record<Row["state"], { tone: "green" | "orange" | "lilac" | "gray"; label: string }> = {
  OK: { tone: "green", label: "Conciliado" },
  DIFF: { tone: "orange", label: "Con diferencias" },
  ARCA_ONLY: { tone: "lilac", label: "Solo en ARCA" },
  IGNORED: { tone: "gray", label: "Ignorado" },
};

export function ArcaReconcile(props: { month: string; canEdit: boolean; onChanged: () => void }) {
  const [direction, setDirection] = useState<Direction>("RECEIVED");
  const [data, setData] = useState<Reco | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [applyingId, setApplyingId] = useState<number | null>(null);

  const reload = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      setData((await api.getArcaReconcile(props.month, direction)) as Reco);
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }, [props.month, direction]);

  useEffect(() => {
    reload();
  }, [reload]);

    async function applyFromArca(row: Row) {
    if (applyingId != null) return;
    setApplyingId(row.id);
    setError(null);
    try {
      const res = (await api.applyArcaVoucher(row.id, {})) as {
        amount_changed?: boolean;
        amount_skipped?: boolean;
        amount?: string;
        arca_total?: string;
        message?: string;
      };
      if (res?.amount_skipped && res.message) {
        notifications.show({
          title: "IVA actualizado (total sin tocar)",
          message: res.message,
          color: "orange",
          autoClose: 12000,
          withBorder: true,
        });
      } else {
        notifySuccess(
          res?.amount_changed
            ? `Gasto actualizado con ARCA (total ${fmtMoney(res.amount ?? row.total)}).`
            : "Gasto actualizado con el detalle de ARCA.",
        );
      }
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setApplyingId(null);
    }
  }
async function toggleIgnore(r: Row) {
    try {
      await api.ignoreArcaVoucher(r.id, !r.ignored);
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  const received = direction === "RECEIVED";

  return (
    <Stack gap="md">
      <ImportModal
        open={showImport}
        direction={direction}
        onClose={() => setShowImport(false)}
        onDone={() => {
          reload();
          props.onChanged();
        }}
      />


      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Group justify="space-between" align="center" gap="sm">
          <SegmentedControl
            color="violet"
            value={direction}
            onChange={(v) => setDirection(v as Direction)}
            data={[
              { value: "RECEIVED", label: "Recibidos (compras)" },
              { value: "ISSUED", label: "Emitidos (ventas)" },
            ]}
          />
          {props.canEdit ? (
            <Button variant="primary" onClick={() => setShowImport(true)}>
              <IconFileImport size={16} style={{ marginRight: 6 }} /> Importar CSV de ARCA
            </Button>
          ) : null}
        </Group>
        {data ? (
          <Group gap="xs" mt="md">
            <MutedBadge tone="green">{data.counts.ok} conciliados</MutedBadge>
            <MutedBadge tone="orange">{data.counts.diff} con diferencias</MutedBadge>
            <MutedBadge tone="lilac">{data.counts.arca_only} solo en ARCA</MutedBadge>
            {data.counts.ignored ? <MutedBadge tone="gray">{data.counts.ignored} ignorados</MutedBadge> : null}
          </Group>
        ) : null}
        <Text size="xs" c="dimmed" mt="sm">
          {received
            ? "Los comprobantes que están en ARCA pero no se cargaron como gasto suman igual al libro de IVA compras (podés ignorar los que no correspondan)."
            : "Las facturas emitidas en ARCA que no están en el sistema suman igual al libro de IVA ventas."}
        </Text>
      </Card>

      {data && data.imported_count === 0 && !loading ? (
        <Alert color="violet" variant="light" title="Todavía no importaste este mes">
          Descargá el CSV desde ARCA → Mis Comprobantes → {received ? "Recibidos" : "Emitidos"} → Exportar, y usá
          "Importar CSV de ARCA".
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Title order={5} mb="md">Comprobantes de ARCA del mes</Title>
        <Table.ScrollContainer minWidth={900}>
          <Table highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Fecha</Table.Th>
                <Table.Th>Comprobante</Table.Th>
                <Table.Th>{received ? "Emisor" : "Cliente"}</Table.Th>
                <Table.Th ta="right">IVA</Table.Th>
                <Table.Th ta="right">Total</Table.Th>
                <Table.Th>Estado</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {loading ? (
                Array.from({ length: 3 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: 7 }).map((__, j) => (
                      <Table.Td key={j}><Skeleton height={18} width="70%" /></Table.Td>
                    ))}
                  </Table.Tr>
                ))
              ) : data && data.rows.length ? (
                data.rows.map((r) => {
                  const ui = STATE_UI[r.state];
                  return (
                    <Table.Tr key={r.id}>
                      <Table.Td>{fmtDate(r.date)}</Table.Td>
                      <Table.Td>
                        <Text size="sm">{r.type_label}</Text>
                        <Text size="xs" c="dimmed">{r.number}</Text>
                      </Table.Td>
                      <Table.Td maw={240}>
                        <Text size="sm" lineClamp={1}>{r.name || "-"}</Text>
                        <Text size="xs" c="dimmed">{r.doc_formatted}</Text>
                      </Table.Td>
                      <Table.Td ta="right">{fmtMoney(r.iva)}</Table.Td>
                      <Table.Td ta="right" fw={600}>{fmtMoney(r.total)}</Table.Td>
                      <Table.Td>
                        <MutedBadge tone={ui.tone} size="sm">{ui.label}</MutedBadge>
                        {r.match ? (
                          <Text size="xs" c="dimmed">
                            {received ? `Gasto #${r.match.expense_id}` : `Factura #${r.match.invoice_id}`}
                          </Text>
                        ) : null}
                        {r.diffs.map((d) => (
                          <Text key={d} size="xs" c="orange">{d}</Text>
                        ))}
                      </Table.Td>
                      <Table.Td>
                        {props.canEdit ? (
                          <Group gap={4} wrap="nowrap">
                            {received && r.match && r.state === "DIFF" && r.suggestion ? (
                              <Tooltip label="Aplicar al gasto el tipo, IVA y total que informa ARCA">
                                <span>
                                  <Button
                                    variant="primaryLight"
                                    loading={applyingId === r.id}
                                    disabled={applyingId != null && applyingId !== r.id}
                                    onClick={() => applyFromArca(r)}
                                  >
                                    Ajustar con ARCA
                                  </Button>
                                </span>
                              </Tooltip>
                            ) : null}
                            {r.state === "ARCA_ONLY" ? (
                              <Button variant="ghost" onClick={() => toggleIgnore(r)}>Ignorar</Button>
                            ) : null}
                            {r.state === "IGNORED" ? (
                              <Button variant="ghost" onClick={() => toggleIgnore(r)}>Restaurar</Button>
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
                    No hay comprobantes importados para este mes.
                  </Table.Td>
                </Table.Tr>
              )}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Card>

      {data && data.imported_count > 0 && data.missing.length ? (
        <Card withBorder padding="lg" radius="md">
          <Title order={5}>{received ? "Gastos con factura que no figuran en ARCA" : "Facturas del sistema que no figuran en ARCA"}</Title>
          <Text size="xs" c="dimmed" mb="md">
            {received
              ? "Puede ser un error de CUIT o de número al cargarla, o que ARCA todavía no la muestre."
              : "Revisá que se hayan emitido correctamente (CAE) o que el CSV cubra todo el mes."}
          </Text>
          <Table>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Fecha</Table.Th>
                <Table.Th>Comprobante</Table.Th>
                <Table.Th>{received ? "Emisor / detalle" : "Cliente"}</Table.Th>
                <Table.Th ta="right">Total</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.missing.map((m) => (
                <Table.Tr key={`${m.expense_id ?? m.invoice_id}`}>
                  <Table.Td>{fmtDate(m.date)}</Table.Td>
                  <Table.Td>{m.invoice_type ?? ""} {m.number}</Table.Td>
                  <Table.Td>{received ? `${m.doc_formatted} · ${m.detail}` : m.client}</Table.Td>
                  <Table.Td ta="right">{fmtMoney(m.total)}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      ) : null}
    </Stack>
  );
}
