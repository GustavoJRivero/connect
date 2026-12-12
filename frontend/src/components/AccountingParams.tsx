import React, { useCallback, useEffect, useState } from "react";
import { ActionIcon, Alert, Card, Group, Modal, NumberInput, Skeleton, Stack, Switch, Table, TagsInput, Text, TextInput, Title, Tooltip } from "@mantine/core";
import { IconPencil } from "@tabler/icons-react";
import { api } from "../api";
import { fmtMoney, formatApiError } from "../format";
import { notifySuccess } from "../notify";
import { Button, MutedBadge } from "../ui";

export type IibbItem = {
  month: string;
  base: string;
  tax: string;
  surcharge: string;
  total: string;
  perception: string;
  carry_in: string;
  carry_manual: boolean;
  carry_note: string | null;
  before_opening: boolean;
  payable: string;
  in_favor: string;
};
export type IibbSummary = {
  jurisdiction: string;
  enabled: boolean;
  rate: string;
  surcharge_pct: string;
  items: IibbItem[];
};

type AccountingConfig = {
  iva_rates: string[];
  iibb: { jurisdiction: string; enabled: boolean; rate: string; surcharge: string };
  defaults: { iva_rates: string[]; iibb_rate: string; iibb_surcharge: string };
};

export function pctLabel(v: string | number): string {
  return `${String(v).replace(".", ",")}%`;
}

function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  const s = new Date(y, m - 1, 1).toLocaleDateString("es-AR", { month: "long", year: "numeric" });
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function IibbCarryModal(props: { row: IibbItem | null; onClose: () => void; onDone: () => void }) {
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
        await api.clearIibbCarry(row.month);
        notifySuccess("Ajuste eliminado: el saldo de IIBB vuelve a calcularse solo.");
      } else {
        const n = typeof amount === "number" ? amount : Number(String(amount).replace(",", "."));
        if (!Number.isFinite(n) || n < 0) {
          setError("Ingresá un monto válido (0 o más).");
          setBusy(false);
          return;
        }
        await api.setIibbCarry(row.month, n.toFixed(2), note.trim());
        notifySuccess("Saldo a favor de IIBB ajustado.");
      }
      props.onDone();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      opened={row != null}
      onClose={props.onClose}
      title={row ? `Saldo a favor de IIBB que entra a ${monthLabel(row.month)}` : ""}
      size="md"
    >
      {row ? (
        <Stack gap="md">
          {error ? <Alert color="red">{error}</Alert> : null}
          <Text size="sm">
            Indicá el saldo a favor de IIBB con el que arrancás este mes (por ejemplo, el de tu última declaración).
            Reemplaza al arrastre calculado y no hace falta cargar los meses anteriores.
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

/** Ingresos Brutos mensuales: alícuota sobre el neto gravado de ventas + adicional sobre ese impuesto. */
export function IibbTab(props: {
  summary: IibbSummary | null;
  month: string;
  loading: boolean;
  canEdit: boolean;
  onPick: (m: string) => void;
  onChanged: () => void;
}) {
  const s = props.summary;
  const [carryRow, setCarryRow] = useState<IibbItem | null>(null);
  return (
    <Card withBorder padding="lg" radius="md">
      <IibbCarryModal
        row={carryRow}
        onClose={() => setCarryRow(null)}
        onDone={() => {
          setCarryRow(null);
          props.onChanged();
        }}
      />
      <Title order={5} mb="xs">
        Ingresos Brutos · {s?.jurisdiction ?? "Chaco"}
      </Title>
      <Text size="xs" c="dimmed" mb="md">
        {s
          ? `Se calcula ${pctLabel(s.rate)} sobre el neto gravado de ventas (la base imponible del IVA, ya sin IVA) y un adicional de ${pctLabel(
              s.surcharge_pct,
            )} sobre ese impuesto. Las percepciones se descuentan como pago a cuenta y un saldo a favor se arrastra al mes siguiente. Si recién empezás, ajustá el saldo inicial con el lápiz. Las alícuotas se cambian en Configuración → Impuestos.`
          : " "}
      </Text>
      {s && !s.enabled ? (
        <Alert color="yellow" variant="light" mb="md">
          El cálculo de IIBB está desactivado en Configuración → Impuestos.
        </Alert>
      ) : null}
      <Table.ScrollContainer minWidth={980}>
        <Table highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Mes</Table.Th>
              <Table.Th ta="right">Base imponible</Table.Th>
              <Table.Th ta="right">Total IIBB</Table.Th>
              <Table.Th ta="right">Percepciones</Table.Th>
              <Table.Th ta="right">A favor anterior</Table.Th>
              <Table.Th ta="right">A pagar</Table.Th>
              <Table.Th ta="right">A favor</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {props.loading || !s
              ? Array.from({ length: 4 }).map((_, i) => (
                  <Table.Tr key={i}>
                    {Array.from({ length: 8 }).map((__, j) => (
                      <Table.Td key={j}>
                        <Skeleton height={18} width="70%" />
                      </Table.Td>
                    ))}
                  </Table.Tr>
                ))
              : [...s.items].reverse().map((r) => (
                  <Table.Tr
                    key={r.month}
                    bg={r.month === props.month ? "var(--mantine-color-violet-light)" : undefined}
                    style={{ cursor: "pointer", opacity: r.before_opening ? 0.5 : 1 }}
                    onClick={() => props.onPick(r.month)}
                  >
                    <Table.Td>{monthLabel(r.month)}</Table.Td>
                    <Table.Td ta="right">{fmtMoney(r.base)}</Table.Td>
                    <Table.Td ta="right">
                      {fmtMoney(r.total)}
                      <Text span size="xs" c="dimmed">
                        {" "}
                        ({fmtMoney(r.tax)} + {fmtMoney(r.surcharge)})
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right">{Number(r.perception) > 0 ? fmtMoney(r.perception) : "-"}</Table.Td>
                    <Table.Td ta="right" c="dimmed">
                      {Number(r.carry_in) > 0 ? fmtMoney(r.carry_in) : "-"}
                      {r.carry_manual ? (
                        <Tooltip label={r.carry_note ? `Ajustado a mano: ${r.carry_note}` : "Ajustado a mano"}>
                          <span>
                            {" "}
                            <MutedBadge tone="lilac" size="xs">
                              ajustado
                            </MutedBadge>
                          </span>
                        </Tooltip>
                      ) : null}
                    </Table.Td>
                    <Table.Td ta="right" fw={600}>
                      {Number(r.payable) > 0 ? fmtMoney(r.payable) : "-"}
                    </Table.Td>
                    <Table.Td ta="right" fw={600} c="teal">
                      {Number(r.in_favor) > 0 ? fmtMoney(r.in_favor) : "-"}
                    </Table.Td>
                    <Table.Td>
                      {props.canEdit ? (
                        <Tooltip label="Ajustar el saldo a favor que entra a este mes">
                          <ActionIcon
                            variant="subtle"
                            color="violet"
                            aria-label="Ajustar saldo anterior de IIBB"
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
                ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </Card>
  );
}
function toPct(v: number | string): number {
  return typeof v === "number" ? v : Number(String(v).replace(",", "."));
}

/** Alícuotas de IVA habilitadas y parámetros de IIBB. */
export function ParamsTab(props: { canEdit: boolean; onSaved?: () => void }) {
  const [cfg, setCfg] = useState<AccountingConfig | null>(null);
  const [rates, setRates] = useState<string[]>([]);
  const [enabled, setEnabled] = useState(true);
  const [rate, setRate] = useState<number | string>("");
  const [surcharge, setSurcharge] = useState<number | string>("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const apply = useCallback((c: AccountingConfig) => {
    setCfg(c);
    setRates(c.iva_rates);
    setEnabled(c.iibb.enabled);
    setRate(Number(c.iibb.rate));
    setSurcharge(Number(c.iibb.surcharge));
  }, []);

  useEffect(() => {
    api
      .getAccountingConfig()
      .then((c) => apply(c as AccountingConfig))
      .catch((e: unknown) => setError(formatApiError(e)));
  }, [apply]);

  async function save() {
    if (saving) return;
    setError(null);
    const clean = rates.map((r) => r.trim().replace(",", ".").replace(/%$/, ""));
    if (!clean.length || clean.some((r) => r === "" || !Number.isFinite(Number(r)) || Number(r) < 0 || Number(r) > 100)) {
      return setError("Las alícuotas de IVA tienen que ser números entre 0 y 100 (ej. 21, 10,5).");
    }
    const r = toPct(rate);
    const sc = toPct(surcharge);
    if (!Number.isFinite(r) || r < 0 || r > 100) return setError("La alícuota de IIBB no es válida.");
    if (!Number.isFinite(sc) || sc < 0 || sc > 100) return setError("El adicional de IIBB no es válido.");
    setSaving(true);
    try {
      const res = await api.updateAccountingConfig({
        iva_rates: clean,
        iibb: { enabled, rate: String(r), surcharge: String(sc) },
      });
      apply(res as AccountingConfig);
      notifySuccess("Parámetros guardados.");
      props.onSaved?.();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  function restoreDefaults() {
    if (!cfg) return;
    setRates(cfg.defaults.iva_rates);
    setRate(Number(cfg.defaults.iibb_rate));
    setSurcharge(Number(cfg.defaults.iibb_surcharge));
    setEnabled(true);
  }

  const r = toPct(rate);
  const sc = toPct(surcharge);
  const sampleBase = 100000;
  const tax = Number.isFinite(r) ? (sampleBase * r) / 100 : 0;
  const extra = Number.isFinite(sc) ? (tax * sc) / 100 : 0;

  if (!cfg) return error ? <Alert color="red">{error}</Alert> : <Skeleton height={200} />;

  return (
    <Stack gap="md">
      {error ? (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder padding="lg" radius="md">
        <Title order={5} mb="xs">
          Alícuotas de IVA
        </Title>
        <Text size="xs" c="dimmed" mb="sm">
          Son las alícuotas que se pueden elegir al cargar una factura A en Ingresos y egresos. Escribí el porcentaje y
          apretá Enter. (La alícuota por defecto para facturar con CAE se elige en ARCA.)
        </Text>
        <TagsInput
          aria-label="Alícuotas de IVA"
          placeholder="Ej. 21"
          value={rates}
          onChange={setRates}
          disabled={!props.canEdit}
          splitChars={[",", " "]}
          rightSection={<Text size="xs">%</Text>}
        />
      </Card>

      <Card withBorder padding="lg" radius="md">
        <Group justify="space-between" mb="xs">
          <Title order={5}>Ingresos Brutos · {cfg.iibb.jurisdiction}</Title>
          <Switch
            label="Calcular IIBB"
            checked={enabled}
            disabled={!props.canEdit}
            onChange={(e) => setEnabled(e.currentTarget.checked)}
          />
        </Group>
        <Text size="xs" c="dimmed" mb="sm">
          Impuesto = alícuota × neto gravado de ventas del mes. Al resultado se le suma un adicional (porcentaje sobre el
          impuesto determinado).
        </Text>
        <Group grow align="flex-start">
          <NumberInput
            label="Alícuota IIBB"
            suffix=" %"
            decimalSeparator=","
            decimalScale={2}
            min={0}
            max={100}
            hideControls
            disabled={!props.canEdit}
            value={rate}
            onChange={setRate}
          />
          <NumberInput
            label="Adicional sobre el impuesto"
            suffix=" %"
            decimalSeparator=","
            decimalScale={2}
            min={0}
            max={100}
            hideControls
            disabled={!props.canEdit}
            value={surcharge}
            onChange={setSurcharge}
          />
        </Group>
        <Text size="sm" mt="sm" c="dimmed">
          Ejemplo: sobre un neto gravado de {fmtMoney(sampleBase)} → IIBB {fmtMoney(tax)} + adicional {fmtMoney(extra)} ={" "}
          <b>{fmtMoney(tax + extra)}</b>
        </Text>
      </Card>

      {props.canEdit ? (
        <Group justify="space-between">
          <Button variant="ghost" onClick={restoreDefaults}>
            Restaurar valores por defecto
          </Button>
          <Button variant="primary" loading={saving} onClick={save}>
            Guardar parámetros
          </Button>
        </Group>
      ) : (
        <Text size="xs" c="dimmed">
          Solo los administradores modifican estos parámetros. Los cambios aplican a todos los meses.
        </Text>
      )}
    </Stack>
  );
}
