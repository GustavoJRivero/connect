import React, { useEffect, useState } from "react";
import {
  ActionIcon,
  Alert,
  FileInput,
  Grid,
  Group,
  Image,
  Loader,
  Modal,
  Paper,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Text,
  TextInput,
  Textarea,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconTrash } from "@tabler/icons-react";
import { api } from "../api";
import { Button } from "../ui";
import { fmtMoney, formatApiError, todayISO } from "../format";
import { compressImage } from "../imageCompress";
import { notifySuccess } from "../notify";

const EXPENSE_METHODS = [
  { value: "CASH", label: "Efectivo" },
  { value: "TRANSFER", label: "Transferencia" },
  { value: "CARD", label: "Tarjeta" },
];

const INCOME_METHODS = [
  { value: "CASH", label: "Efectivo" },
  { value: "TRANSFER", label: "Transferencia" },
  { value: "CARD", label: "Tarjeta" },
  { value: "MERCADOPAGO", label: "Mercado Pago" },
];

type ReceiptKind = "INVOICE" | "OTHER";

const INVOICE_TYPES = [
  { value: "A", label: "Factura A" },
  { value: "B", label: "Factura B" },
  { value: "C", label: "Factura C" },
];

const DEFAULT_IVA_RATES = ["0", "2.5", "5", "10.5", "21", "27"];

export type CashCategory = {
  id: number;
  name: string;
  cost_type: "CF" | "CV" | null;
  kind: "EXPENSE" | "INCOME";
  active: boolean;
  sort_order: number;
};

export type CashRecurring = {
  id: number;
  category_id: number;
  category: CashCategory | null;
  detail: string;
  default_amount: string | null;
  payment_method: string;
  day_of_month: number;
  active: boolean;
};

function rateLabel(r: string): string {
  return r === "0" ? "0% (exento)" : `${r.replace(".", ",")}%`;
}

function toNum(v: number | string): number {
  return typeof v === "number" ? v : Number(String(v).replace(",", "."));
}

function categoryOptionLabel(c: CashCategory): string {
  return c.cost_type ? `${c.cost_type} · ${c.name}` : c.name;
}

export function ExpenseModal(props: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const [detail, setDetail] = useState("");
  const [amount, setAmount] = useState<number | string>("");
  const [spentAt, setSpentAt] = useState(todayISO());
  const [method, setMethod] = useState("CASH");
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [categories, setCategories] = useState<CashCategory[]>([]);
  const [kind, setKind] = useState<ReceiptKind>("INVOICE");
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [cuit, setCuit] = useState("");
  const [invoiceType, setInvoiceType] = useState("A");
  const [net, setNet] = useState<number | string>("");
  const [ivaRate, setIvaRate] = useState("21");
  const [ivaAmount, setIvaAmount] = useState<number | string>("");
  const [withholding, setWithholding] = useState<number | string>("");
  const [iibbPerception, setIibbPerception] = useState<number | string>("");
  const [ivaRates, setIvaRates] = useState<string[]>(DEFAULT_IVA_RATES);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!props.open) return;
    setDetail("");
    setAmount("");
    setSpentAt(todayISO());
    setMethod("CASH");
    setCategoryId(null);
    setKind("INVOICE");
    setInvoiceNumber("");
    setCuit("");
    setInvoiceType("A");
    setNet("");
    setIvaRate("21");
    setIvaAmount("");
    setWithholding("");
    setIibbPerception("");
    setFile(null);
    setError(null);
  }, [props.open]);

  // Alícuotas habilitadas (se administran en Contabilidad → Parámetros).
  useEffect(() => {
    if (!props.open) return;
    let alive = true;
    Promise.all([api.getCashboxConfig(), api.listCashCategories({ kind: "EXPENSE" })])
      .then(([c, cats]) => {
        if (!alive) return;
        const rates = (c as { iva_rates?: string[] }).iva_rates;
        if (rates?.length) {
          setIvaRates(rates);
          setIvaRate((cur) => (rates.includes(cur) ? cur : rates.includes("21") ? "21" : rates[rates.length - 1]));
        }
        setCategories(((cats as { items?: CashCategory[] }).items ?? []) as CashCategory[]);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [props.open]);

  // El IVA se calcula a partir del neto y la alícuota; se puede corregir a mano (redondeos de la factura).
  useEffect(() => {
    const n = toNum(net);
    if (Number.isFinite(n) && n > 0) setIvaAmount(Math.round(n * Number(ivaRate)) / 100);
    else setIvaAmount("");
  }, [net, ivaRate]);

  useEffect(() => {
    if (!file) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  async function save() {
    if (saving) return;
    setError(null);
    const n = typeof amount === "number" ? amount : Number(String(amount).replace(",", "."));
    if (detail.trim().length < 3) return setError("Escribí el detalle del gasto.");
    if (!Number.isFinite(n) || n <= 0) return setError("Ingresá un monto válido.");
    if (kind === "INVOICE") {
      if (!invoiceNumber.trim()) return setError("Ingresá el número de factura (ej. 0001-00001234).");
      if (cuit.replace(/\D/g, "").length !== 11) return setError("El CUIT del emisor debe tener 11 dígitos.");
      if (invoiceType === "A") {
        const nn = toNum(net);
        const ii = toNum(ivaAmount);
        if (!Number.isFinite(nn) || nn <= 0) return setError("Ingresá el neto gravado de la factura.");
        if (!Number.isFinite(ii) || ii < 0) return setError("Ingresá el IVA de la factura.");
        const ww = withholding === "" ? 0 : toNum(withholding);
        if (!Number.isFinite(ww) || ww < 0) return setError("La retención de IVA no es válida.");
      }
      const ib = iibbPerception === "" ? 0 : toNum(iibbPerception);
      if (!Number.isFinite(ib) || ib < 0) return setError("La percepción de IIBB no es válida.");
      const taxes =
        (invoiceType === "A" ? toNum(net) + toNum(ivaAmount) + (withholding === "" ? 0 : toNum(withholding)) : 0) + ib;
      if (taxes > n + 0.01) return setError("El IVA, las retenciones y las percepciones no pueden superar el total de la factura.");
    } else if (!file) {
      return setError("Adjuntá la foto del comprobante.");
    }

    setSaving(true);
    try {
      const fd = new FormData();
      fd.append("detail", detail.trim());
      fd.append("amount", n.toFixed(2));
      fd.append("spent_at", spentAt);
      fd.append("payment_method", method);
      if (categoryId) fd.append("category_id", categoryId);
      fd.append("receipt_kind", kind);
      if (kind === "INVOICE") {
        fd.append("invoice_number", invoiceNumber.trim());
        fd.append("issuer_cuit", cuit.trim());
        fd.append("invoice_type", invoiceType);
        if (invoiceType === "A") {
          fd.append("net_amount", toNum(net).toFixed(2));
          fd.append("iva_rate", ivaRate);
          fd.append("iva_amount", toNum(ivaAmount).toFixed(2));
          if (withholding !== "" && toNum(withholding) > 0) fd.append("iva_withholding", toNum(withholding).toFixed(2));
        }
        if (iibbPerception !== "" && toNum(iibbPerception) > 0) fd.append("iibb_perception", toNum(iibbPerception).toFixed(2));
      } else if (file) {
        const small = await compressImage(file);
        fd.append("receipt", small, small.name);
      }
      const res = (await api.createExpense(fd)) as { requires_approval?: boolean; message?: string };
      if (res?.requires_approval) {
        notifications.show({
          title: "Pendiente de aprobación",
          message: res.message ?? "El gasto superó el tope diario y quedó pendiente de aprobación.",
          color: "orange",
          autoClose: 9000,
          withBorder: true,
        });
      } else {
        notifySuccess("Gasto registrado.");
      }
      props.onSaved();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      opened={props.open}
      onClose={props.onClose}
      title="Registrar gasto"
      size="lg"
      styles={{ body: { paddingTop: 8 } }}
    >
      <Stack gap="sm">
        {error ? (
          <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        ) : null}

        <Textarea
          label="Detalle"
          placeholder="Ej. Cable UTP y conectores para instalaciones"
          withAsterisk
          autosize
          minRows={1}
          maxRows={2}
          maxLength={500}
          value={detail}
          onChange={(e) => setDetail(e.currentTarget.value)}
        />

        <Grid gutter="sm">
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <NumberInput
              label="Monto"
              withAsterisk
              prefix="$ "
              thousandSeparator="."
              decimalSeparator=","
              decimalScale={2}
              min={0}
              hideControls
              value={amount}
              onChange={setAmount}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <TextInput
              label="Fecha"
              type="date"
              max={todayISO()}
              value={spentAt}
              onChange={(e) => setSpentAt(e.currentTarget.value)}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <Select
              label="Se pagó con"
              data={EXPENSE_METHODS}
              value={method}
              onChange={(v) => v && setMethod(v)}
              allowDeselect={false}
            />
          </Grid.Col>
          <Grid.Col span={12}>
            <Select
              label="Categoría"
              placeholder={categories.length ? "Opcional" : "Sin categorías configuradas"}
              data={categories.map((c) => ({ value: String(c.id), label: categoryOptionLabel(c) }))}
              value={categoryId}
              onChange={setCategoryId}
              clearable
              searchable
            />
          </Grid.Col>
        </Grid>

        <SegmentedControl
          fullWidth
          color="violet"
          value={kind}
          onChange={(v) => setKind(v as ReceiptKind)}
          data={[
            { value: "INVOICE", label: "Factura" },
            { value: "OTHER", label: "Otro comprobante" },
          ]}
        />

        {kind === "INVOICE" ? (
          <Stack gap="sm">
            <Grid gutter="sm">
              <Grid.Col span={{ base: 12, sm: 3 }}>
                <Select
                  label="Tipo de factura"
                  data={INVOICE_TYPES}
                  value={invoiceType}
                  onChange={(v) => v && setInvoiceType(v)}
                  allowDeselect={false}
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 4 }}>
                <TextInput
                  label="Número de factura"
                  placeholder="0001-00001234"
                  withAsterisk
                  value={invoiceNumber}
                  onChange={(e) => setInvoiceNumber(e.currentTarget.value)}
                />
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 5 }}>
                <TextInput
                  label="CUIT del emisor"
                  placeholder="30-12345678-9"
                  withAsterisk
                  inputMode="numeric"
                  value={cuit}
                  onChange={(e) => setCuit(e.currentTarget.value)}
                />
              </Grid.Col>
              {invoiceType === "A" ? (
                <>
                  <Grid.Col span={{ base: 12, sm: 4 }}>
                    <NumberInput
                      label="Neto gravado"
                      withAsterisk
                      prefix="$ "
                      thousandSeparator="."
                      decimalSeparator=","
                      decimalScale={2}
                      min={0}
                      hideControls
                      value={net}
                      onChange={setNet}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 4 }}>
                    <Select
                      label="Alícuota IVA"
                      data={ivaRates.map((r) => ({ value: r, label: rateLabel(r) }))}
                      value={ivaRate}
                      onChange={(v) => v && setIvaRate(v)}
                      allowDeselect={false}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 4 }}>
                    <NumberInput
                      label="IVA (crédito fiscal)"
                      prefix="$ "
                      thousandSeparator="."
                      decimalSeparator=","
                      decimalScale={2}
                      min={0}
                      hideControls
                      value={ivaAmount}
                      onChange={setIvaAmount}
                    />
                  </Grid.Col>
                </>
              ) : (
                <Grid.Col span={12}>
                  <Text size="xs" c="dimmed">
                    Las facturas B y C no dan crédito fiscal de IVA.
                  </Text>
                </Grid.Col>
              )}
            </Grid>

            <Paper withBorder p="sm" radius="md">
              <Text size="xs" fw={600} c="dimmed" tt="uppercase" mb={8} style={{ letterSpacing: "0.04em" }}>
                Retenciones y percepciones
              </Text>
              <Grid gutter="sm">
                {invoiceType === "A" ? (
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <NumberInput
                      label="Retención de IVA"
                      prefix="$ "
                      thousandSeparator="."
                      decimalSeparator=","
                      decimalScale={2}
                      min={0}
                      hideControls
                      value={withholding}
                      onChange={setWithholding}
                    />
                  </Grid.Col>
                ) : null}
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <NumberInput
                    label="Percepción de IIBB"
                    prefix="$ "
                    thousandSeparator="."
                    decimalSeparator=","
                    decimalScale={2}
                    min={0}
                    hideControls
                    value={iibbPerception}
                    onChange={setIibbPerception}
                  />
                </Grid.Col>
              </Grid>
              <Text size="xs" c="dimmed" mt={8}>
                Opcional. Se descuentan del IVA o del IIBB a pagar. Consultá la factura en ARCA con el número y el CUIT.
              </Text>
            </Paper>
          </Stack>
        ) : (
          <Stack gap="xs">
            <FileInput
              label="Foto del comprobante"
              description="Se comprime automáticamente"
              placeholder="Tomar foto o elegir imagen"
              accept="image/*"
              withAsterisk
              clearable
              value={file}
              onChange={setFile}
              fileInputProps={{ capture: "environment" }}
            />
            {preview ? <Image src={preview} alt="Vista previa del comprobante" mah={160} fit="contain" radius="sm" /> : null}
          </Stack>
        )}

        <Group justify="flex-end">
          <Button variant="primary" loading={saving} onClick={save}>
            Registrar gasto
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function IncomeModal(props: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const [detail, setDetail] = useState("");
  const [amount, setAmount] = useState<number | string>("");
  const [receivedAt, setReceivedAt] = useState(todayISO());
  const [method, setMethod] = useState("CASH");
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [categories, setCategories] = useState<CashCategory[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!props.open) return;
    setDetail("");
    setAmount("");
    setReceivedAt(todayISO());
    setMethod("CASH");
    setCategoryId(null);
    setError(null);
    let alive = true;
    api
      .listCashCategories({ kind: "INCOME" })
      .then((cats) => {
        if (alive) setCategories(((cats as { items?: CashCategory[] }).items ?? []) as CashCategory[]);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [props.open]);

  async function save() {
    if (saving) return;
    setError(null);
    const n = typeof amount === "number" ? amount : Number(String(amount).replace(",", "."));
    if (detail.trim().length < 3) return setError("Escribí el detalle del ingreso.");
    if (!Number.isFinite(n) || n <= 0) return setError("Ingresá un monto válido.");
    setSaving(true);
    try {
      await api.createManualIncome({
        amount: n.toFixed(2),
        method,
        detail: detail.trim(),
        received_at: receivedAt,
        category_id: categoryId ? Number(categoryId) : null,
      });
      notifySuccess("Ingreso registrado.");
      props.onSaved();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal opened={props.open} onClose={props.onClose} title="Registrar ingreso manual" size="md">
      <Stack gap="md">
        {error ? (
          <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        ) : null}
        <Text size="xs" c="dimmed">
          Para ingresos que no son cobros a clientes (los cobros se toman solos de Pagos).
        </Text>
        <Textarea
          label="Detalle"
          placeholder="Ej. Venta de router usado"
          withAsterisk
          autosize
          minRows={2}
          maxLength={500}
          value={detail}
          onChange={(e) => setDetail(e.currentTarget.value)}
        />
        <Grid>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <NumberInput
              label="Monto"
              withAsterisk
              prefix="$ "
              thousandSeparator="."
              decimalSeparator=","
              decimalScale={2}
              min={0}
              hideControls
              value={amount}
              onChange={setAmount}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <TextInput
              label="Fecha"
              type="date"
              max={todayISO()}
              value={receivedAt}
              onChange={(e) => setReceivedAt(e.currentTarget.value)}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <Select
              label="Medio"
              data={INCOME_METHODS}
              value={method}
              onChange={(v) => v && setMethod(v)}
              allowDeselect={false}
            />
          </Grid.Col>
          <Grid.Col span={12}>
            <Select
              label="Categoría"
              placeholder={categories.length ? "Opcional" : "Sin categorías configuradas"}
              data={categories.map((c) => ({ value: String(c.id), label: categoryOptionLabel(c) }))}
              value={categoryId}
              onChange={setCategoryId}
              clearable
              searchable
            />
          </Grid.Col>
        </Grid>
        <Stack gap="xs" align="flex-end">
          <Button variant="primary" loading={saving} onClick={save}>
            Registrar ingreso
          </Button>
        </Stack>
      </Stack>
    </Modal>
  );
}

export function FulfillExpenseModal(props: {
  expense: {
    id: number;
    detail: string;
    spent_at: string;
    payment_method: string;
    category?: CashCategory | null;
    default_amount?: string | null;
  } | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [amount, setAmount] = useState<number | string>("");
  const [spentAt, setSpentAt] = useState(todayISO());
  const [method, setMethod] = useState("CASH");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!props.expense) return;
    setAmount(props.expense.default_amount ? Number(props.expense.default_amount) : "");
    setSpentAt(props.expense.spent_at || todayISO());
    setMethod(props.expense.payment_method || "CASH");
    setError(null);
  }, [props.expense]);

  async function save() {
    if (!props.expense || saving) return;
    setError(null);
    const n = typeof amount === "number" ? amount : Number(String(amount).replace(",", "."));
    if (!Number.isFinite(n) || n <= 0) return setError("Ingresá un monto válido.");
    setSaving(true);
    try {
      const res = (await api.fulfillExpense(props.expense.id, {
        amount: n.toFixed(2),
        payment_method: method,
        spent_at: spentAt,
      })) as { requires_approval?: boolean; message?: string };
      if (res?.requires_approval) {
        notifications.show({
          title: "Pendiente de aprobación",
          message: res.message ?? "El gasto superó el tope diario y quedó pendiente de aprobación.",
          color: "orange",
          autoClose: 9000,
          withBorder: true,
        });
      } else {
        notifySuccess("Monto cargado.");
      }
      props.onSaved();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  const open = props.expense != null;
  return (
    <Modal opened={open} onClose={props.onClose} title="Cargar monto del gasto fijo" size="md">
      <Stack gap="md">
        {error ? (
          <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        ) : null}
        {props.expense ? (
          <Text size="sm">
            {props.expense.category ? (
              <Text span fw={600}>
                {props.expense.category.cost_type} · {props.expense.category.name}
                {" · "}
              </Text>
            ) : null}
            {props.expense.detail}
          </Text>
        ) : null}
        <Grid>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <NumberInput
              label="Monto"
              withAsterisk
              prefix="$ "
              thousandSeparator="."
              decimalSeparator=","
              decimalScale={2}
              min={0}
              hideControls
              value={amount}
              onChange={setAmount}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <TextInput
              label="Fecha"
              type="date"
              max={todayISO()}
              value={spentAt}
              onChange={(e) => setSpentAt(e.currentTarget.value)}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 4 }}>
            <Select
              label="Se pagó con"
              data={EXPENSE_METHODS}
              value={method}
              onChange={(v) => v && setMethod(v)}
              allowDeselect={false}
            />
          </Grid.Col>
        </Grid>
        <Group justify="flex-end">
          <Button variant="primary" loading={saving} onClick={save}>
            Guardar monto
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

export function CashCategoriesConfigModal(props: { open: boolean; onClose: () => void; onChanged: () => void }) {
  const [tab, setTab] = useState<"EXPENSE" | "INCOME" | "RECURRING">("EXPENSE");
  const [categories, setCategories] = useState<CashCategory[]>([]);
  const [recurring, setRecurring] = useState<CashRecurring[]>([]);
  const [name, setName] = useState("");
  const [costType, setCostType] = useState<"CF" | "CV">("CV");
  const [recCategoryId, setRecCategoryId] = useState<string | null>(null);
  const [recDetail, setRecDetail] = useState("");
  const [recDay, setRecDay] = useState<number | string>(1);
  const [recAmount, setRecAmount] = useState<number | string>("");
  const [recMethod, setRecMethod] = useState("CASH");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function reload() {
    const [cats, rec] = await Promise.all([
      api.listCashCategories({ all: true }),
      api.listCashRecurring({ all: true }),
    ]);
    setCategories(((cats as { items?: CashCategory[] }).items ?? []) as CashCategory[]);
    setRecurring(((rec as { items?: CashRecurring[] }).items ?? []) as CashRecurring[]);
  }

  useEffect(() => {
    if (!props.open) return;
    setError(null);
    setName("");
    setCostType("CV");
    setRecCategoryId(null);
    setRecDetail("");
    setRecDay(1);
    setRecAmount("");
    setRecMethod("CASH");
    reload().catch((e) => setError(formatApiError(e)));
  }, [props.open]);

  const expenseCats = categories.filter((c) => c.kind === "EXPENSE" && c.active);
  const incomeCats = categories.filter((c) => c.kind === "INCOME" && c.active);
  const cfCats = expenseCats.filter((c) => c.cost_type === "CF");
  const shownCats = tab === "INCOME" ? incomeCats : expenseCats;

  async function addCategory() {
    if (busy) return;
    const n = name.trim();
    if (n.length < 2) return setError("Ingresá el nombre de la categoría.");
    setBusy(true);
    setError(null);
    try {
      await api.createCashCategory({
        name: n,
        kind: tab === "INCOME" ? "INCOME" : "EXPENSE",
        ...(tab === "INCOME" ? {} : { cost_type: costType }),
      });
      setName("");
      notifySuccess("Categoría creada.");
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeCategory(id: number) {
    try {
      await api.deleteCashCategory(id);
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function addRecurring() {
    if (busy) return;
    if (!recCategoryId) return setError("Elegí una categoría CF.");
    const detail = recDetail.trim();
    if (detail.length < 2) return setError("Escribí el detalle del gasto fijo.");
    const day = typeof recDay === "number" ? recDay : Number(recDay);
    if (!Number.isFinite(day) || day < 1 || day > 28) return setError("El día del mes debe estar entre 1 y 28.");
    setBusy(true);
    setError(null);
    try {
      const payload: {
        category_id: number;
        detail: string;
        payment_method: string;
        day_of_month: number;
        default_amount?: string;
      } = {
        category_id: Number(recCategoryId),
        detail,
        payment_method: recMethod,
        day_of_month: day,
      };
      const n = typeof recAmount === "number" ? recAmount : Number(String(recAmount).replace(",", "."));
      if (recAmount !== "" && Number.isFinite(n) && n > 0) payload.default_amount = n.toFixed(2);
      await api.createCashRecurring(payload);
      setRecDetail("");
      setRecAmount("");
      notifySuccess("Gasto fijo agregado. Aparecerá pendiente cada mes.");
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeRecurring(id: number) {
    try {
      await api.deleteCashRecurring(id);
      await reload();
      props.onChanged();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  return (
    <Modal opened={props.open} onClose={props.onClose} title="Categorías y gastos fijos" size="lg">
      <Stack gap="md">
        {error ? (
          <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
            {error}
          </Alert>
        ) : null}

        <SegmentedControl
          fullWidth
          color="violet"
          value={tab}
          onChange={(v) => setTab(v as "EXPENSE" | "INCOME" | "RECURRING")}
          data={[
            { value: "EXPENSE", label: "Categorías gasto" },
            { value: "INCOME", label: "Categorías ingreso" },
            { value: "RECURRING", label: "Gastos fijos (CF)" },
          ]}
        />

        {tab === "RECURRING" ? (
          <Stack gap="sm">
            <Text size="xs" c="dimmed">
              Cada mes aparecen como pendientes a cargar monto, para no olvidarlos. Usan categorías CF.
            </Text>
            {recurring.filter((r) => r.active).length === 0 ? (
              <Text size="sm" c="dimmed">
                Todavía no hay gastos fijos.
              </Text>
            ) : (
              recurring
                .filter((r) => r.active)
                .map((r) => (
                  <Group key={r.id} justify="space-between" wrap="nowrap">
                    <Text size="sm">
                      Día {r.day_of_month} · {r.detail}
                      <Text span c="dimmed">
                        {" "}
                        · {r.category ? `${r.category.cost_type} ${r.category.name}` : "Sin categoría"}
                        {r.default_amount ? ` · sug. ${fmtMoney(r.default_amount)}` : ""}
                      </Text>
                    </Text>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label="Quitar gasto fijo"
                      onClick={() => void removeRecurring(r.id)}
                    >
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Group>
                ))
            )}
            <Select
              label="Categoría CF"
              placeholder={cfCats.length ? "Elegí categoría" : "Creá primero una categoría CF de gasto"}
              data={cfCats.map((c) => ({ value: String(c.id), label: categoryOptionLabel(c) }))}
              value={recCategoryId}
              onChange={setRecCategoryId}
              searchable
            />
            <Textarea
              label="Detalle"
              placeholder="Ej. Alquiler local"
              autosize
              minRows={1}
              maxRows={2}
              maxLength={500}
              value={recDetail}
              onChange={(e) => setRecDetail(e.currentTarget.value)}
            />
            <Group grow align="flex-end">
              <NumberInput label="Día del mes" min={1} max={28} value={recDay} onChange={setRecDay} />
              <NumberInput
                label="Monto sugerido"
                prefix="$ "
                thousandSeparator="."
                decimalSeparator=","
                decimalScale={2}
                min={0}
                hideControls
                value={recAmount}
                onChange={setRecAmount}
              />
              <Select
                label="Medio"
                data={EXPENSE_METHODS}
                value={recMethod}
                onChange={(v) => v && setRecMethod(v)}
                allowDeselect={false}
              />
            </Group>
            <Button
              variant="primary"
              disabled={!recCategoryId || recDetail.trim().length < 2}
              loading={busy}
              onClick={() => void addRecurring()}
            >
              Agregar gasto fijo
            </Button>
          </Stack>
        ) : (
          <Stack gap="sm">
            <Text size="xs" c="dimmed">
              {tab === "INCOME"
                ? "Solo el nombre (ej. Venta de equipos, Otros)."
                : "CF = costo fijo · CV = costo variable. El nombre es libre (ej. Alquiler, Insumos)."}
            </Text>
            {shownCats.length === 0 ? (
              <Text size="sm" c="dimmed">
                Todavía no hay categorías.
              </Text>
            ) : (
              shownCats.map((c) => (
                <Group key={c.id} justify="space-between" wrap="nowrap">
                  <Text size="sm">
                    {c.cost_type ? (
                      <>
                        <Text span fw={600}>
                          {c.cost_type}
                        </Text>{" "}
                        · {c.name}
                      </>
                    ) : (
                      c.name
                    )}
                  </Text>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    aria-label="Quitar categoría"
                    onClick={() => void removeCategory(c.id)}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Group>
              ))
            )}
            <Group grow align="flex-end">
              <TextInput
                label="Nombre"
                placeholder={tab === "INCOME" ? "Ej. Venta equipos" : "Ej. Alquiler"}
                value={name}
                onChange={(e) => setName(e.currentTarget.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && name.trim().length >= 2 && !busy) {
                    e.preventDefault();
                    void addCategory();
                  }
                }}
              />
              {tab === "EXPENSE" ? (
                <Select
                  label="Tipo"
                  data={[
                    { value: "CF", label: "CF · Fijo" },
                    { value: "CV", label: "CV · Variable" },
                  ]}
                  value={costType}
                  onChange={(v) => v && setCostType(v as "CF" | "CV")}
                  allowDeselect={false}
                />
              ) : null}
            </Group>
            <Button
              variant="primary"
              disabled={name.trim().length < 2}
              loading={busy}
              onClick={() => void addCategory()}
            >
              Agregar categoría
            </Button>
          </Stack>
        )}
      </Stack>
    </Modal>
  );
}

export function ReceiptModal(props: { expenseId: number | null; onClose: () => void }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (props.expenseId == null) return;
    let cancelled = false;
    let created: string | null = null;
    setUrl(null);
    setError(null);
    api
      .expenseReceiptUrl(props.expenseId)
      .then((u) => {
        if (cancelled) {
          URL.revokeObjectURL(u);
          return;
        }
        created = u;
        setUrl(u);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(formatApiError(e));
      });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
  }, [props.expenseId]);

  return (
    <Modal opened={props.expenseId != null} onClose={props.onClose} title="Comprobante" size="lg" centered>
      {error ? <Alert color="red">{error}</Alert> : null}
      {!url && !error ? <Loader size="sm" /> : null}
      {url ? <Image src={url} alt="Comprobante del gasto" fit="contain" mah="75vh" radius="sm" /> : null}
    </Modal>
  );
}

export function RejectModal(props: {
  expenseId: number | null;
  /** "close" rechaza una rendición en vez de un gasto. */
  kind?: "expense" | "close";
  onClose: () => void;
  onDone: () => void;
}) {
  const isClose = props.kind === "close";
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (props.expenseId != null) {
      setNote("");
      setError(null);
    }
  }, [props.expenseId]);

  async function submit() {
    if (props.expenseId == null || saving) return;
    if (note.trim().length < 3) return setError("Indicá el motivo del rechazo.");
    setSaving(true);
    try {
      if (isClose) await api.rejectCashClose(props.expenseId, note.trim());
      else await api.rejectExpense(props.expenseId, note.trim());
      notifySuccess(isClose ? "Rendición rechazada." : "Gasto rechazado.");
      props.onDone();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal opened={props.expenseId != null} onClose={props.onClose} title={isClose ? "Rechazar rendición" : "Rechazar gasto"} size="md">
      <Stack gap="md">
        {error ? <Alert color="red">{error}</Alert> : null}
        <Textarea
          label="Motivo"
          withAsterisk
          autosize
          minRows={2}
          maxLength={255}
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
        />
        <Stack gap="xs" align="flex-end">
          <Button variant="danger" loading={saving} onClick={submit}>
            Rechazar
          </Button>
        </Stack>
      </Stack>
    </Modal>
  );
}

/** Presentar la rendición de efectivo de un período (la aprueba un administrador). */
export function CloseModal(props: {
  open: boolean;
  from: string;
  to: string;
  expected: string; // efectivo a rendir calculado
  isAdmin: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [counted, setCounted] = useState<number | string>("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (props.open) {
      setCounted(Number(props.expected));
      setNote("");
      setError(null);
    }
  }, [props.open, props.expected]);

  const expectedN = Number(props.expected);
  const countedN = typeof counted === "number" ? counted : Number(String(counted).replace(",", "."));
  const diff = Number.isFinite(countedN) ? countedN - expectedN : null;

  async function save() {
    if (saving) return;
    if (!Number.isFinite(countedN) || countedN < 0) return setError("Ingresá el efectivo contado.");
    setSaving(true);
    setError(null);
    try {
      const res = (await api.createCashClose({
        from: props.from,
        to: props.to,
        counted_amount: countedN.toFixed(2),
        note: note.trim() || undefined,
      })) as { requires_approval?: boolean };
      if (res.requires_approval) {
        notifications.show({
          color: "orange",
          title: "Rendición presentada",
          message: "Quedó pendiente de aprobación de un administrador.",
        });
      } else {
        notifySuccess("Rendición aprobada.");
      }
      props.onSaved();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal opened={props.open} onClose={props.onClose} title="Rendir caja" size="md">
      <Stack gap="md">
        {error ? <Alert color="red">{error}</Alert> : null}
        <Text size="sm">
          Período: <b>{props.from}</b> al <b>{props.to}</b>
        </Text>
        <Text size="sm">
          Efectivo a rendir según el sistema: <b>{fmtMoney(props.expected)}</b>
        </Text>
        <NumberInput
          label="Efectivo contado / entregado"
          withAsterisk
          prefix="$ "
          thousandSeparator="."
          decimalSeparator=","
          decimalScale={2}
          min={0}
          hideControls
          value={counted}
          onChange={setCounted}
        />
        {diff != null && Math.abs(diff) >= 0.005 ? (
          <Alert color={diff < 0 ? "red" : "yellow"} variant="light">
            {diff < 0 ? "Faltante" : "Sobrante"} de {fmtMoney(Math.abs(diff))}. Aclaralo en la nota.
          </Alert>
        ) : null}
        <Textarea
          label="Nota (opcional)"
          autosize
          minRows={2}
          maxLength={500}
          value={note}
          onChange={(e) => setNote(e.currentTarget.value)}
        />
        <Text size="xs" c="dimmed">
          {props.isAdmin
            ? "Como administrador, la rendición queda aprobada al presentarla."
            : "Un administrador debe aprobarla. Mientras tanto, el período queda bloqueado para nuevas cargas."}
        </Text>
        <Stack gap="xs" align="flex-end">
          <Button variant="primary" loading={saving} onClick={save}>
            {props.isAdmin ? "Rendir y aprobar" : "Presentar rendición"}
          </Button>
        </Stack>
      </Stack>
    </Modal>
  );
}
