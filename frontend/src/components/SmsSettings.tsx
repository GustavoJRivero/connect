import React, { useEffect, useRef, useState } from "react";
import {
  Alert, Box, Chip, Group, Loader, NumberInput, Paper, PasswordInput, ScrollArea, Select, SimpleGrid,
  Stack, Switch, Table, Tabs, Text, Textarea, TextInput, ThemeIcon,
} from "@mantine/core";
import {
  IconAlertTriangle, IconCalendarTime, IconCircleCheck, IconKey, IconMessage, IconPlugConnected, IconRefresh, IconShieldLock,
} from "@tabler/icons-react";
import { api } from "../api";
import { fmtDateTime } from "../datetime";
import { fmtMoney, formatApiError } from "../format";
import { notifySuccess } from "../notify";
import { Button, MutedBadge, type BadgeTone } from "../ui";
import { ConfirmDialog, type ConfirmState } from "./ConfirmDialog";
import { FormSection } from "./FormSection";

export type SmsConfig = {
  enabled: boolean;
  portal_alerts: boolean;
  server_url: string;
  username: string;
  password_set: boolean;
  ready: boolean;
  run_hour: number;
  start_after_days: number;
  repeat_days: number;
  max_overdue_days: number;
  weekdays_only: boolean;
  phone_prefix: string;
  template: string;
  portal_url: string;
  support_whatsapp: string;
  support_email: string;
  access_portal: string;
  access_no_portal: string;
  sending_disabled: boolean;
  default_template: string;
  template_vars: string[];
  access_vars: string[];
  last_run_date: string | null;
  last_run_summary: string | null;
};

type SmsForm = Pick<
  SmsConfig,
  "enabled" | "portal_alerts" | "run_hour" | "start_after_days" | "repeat_days" | "max_overdue_days" | "weekdays_only" | "phone_prefix" | "template"
  | "portal_url" | "support_whatsapp" | "support_email" | "access_portal" | "access_no_portal"
> & { server_url: string; username: string; password: string };

type PreviewItem = {
  client_id: number; client_name: string; amount: string; invoices: number; due_date: string; phone: string; body?: string; has_portal: boolean;
};
type Preview = {
  pending_count: number;
  invalid_count: number;
  waiting_count: number;
  with_portal_count: number;
  sms_count: number;
  pending: PreviewItem[];
  invalid: PreviewItem[];
};
type SmsRow = {
  id: number;
  created_at: string;
  client_name: string | null;
  kind: string;
  phone: string;
  body: string;
  status: string;
  error: string | null;
};

const VAR_LABELS: Record<string, string> = {
  nombre: "Nombre",
  importe: "Importe",
  fecha_vencimiento: "Fecha de vencimiento",
  facturas: "Cant. facturas",
  dias: "Días de atraso",
  acceso: "Cómo entrar al portal",
  link: "Link al portal",
};

const ACCESS_VAR_LABELS: Record<string, string> = {
  link: "Link",
  whatsapp: "WhatsApp",
  email: "Email",
  contacto: "WhatsApp o email",
};

const STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  SENT: { label: "Enviado", tone: "green" },
  SIMULATED: { label: "Simulado", tone: "lilac" },
  FAILED: { label: "Error", tone: "red" },
  UNKNOWN: { label: "Sin confirmar", tone: "yellow" },
  PENDING: { label: "En curso", tone: "gray" },
};

const GSM_SAFE = /^[A-Za-z0-9 \n!"#$%&'()*+,\-./:;<=>?@_]$/;
const REPLACEMENTS: Record<string, string> = {
  "“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "…": "...",
  "¿": "", "¡": "", "°": "", "º": "", "ª": "", "\t": " ", "\r": "",
  "[": "(", "]": ")", "{": "(", "}": ")", "|": "/", "\\": "/", "~": "-", "^": "", "`": "'", "\u00a0": " ",
};

/** Mismo criterio que backend/app/sms/text.py. */
function toGsm(text: string): string {
  let out = "";
  for (const ch of text) {
    for (const c of (REPLACEMENTS[ch] ?? ch).normalize("NFKD")) {
      if (GSM_SAFE.test(c)) out += c;
    }
  }
  return out.replace(/ {2,}/g, " ").split("\n").map((l) => l.trim()).join("\n").trim();
}

/** Mismo texto que backend/app/sms/service.py → access_text. */
function accessText(f: SmsForm, hasPortal: boolean): string {
  const contacts: string[] = [];
  if (f.support_whatsapp.trim()) contacts.push(`WhatsApp al ${f.support_whatsapp.trim()}`);
  if (f.support_email.trim()) contacts.push(`email a ${f.support_email.trim()}`);
  const values: Record<string, string> = {
    link: f.portal_url.trim() || "https://tu-dominio/invoices",
    whatsapp: f.support_whatsapp.trim(),
    email: f.support_email.trim(),
    contacto: contacts.join(" o "),
  };
  const template = hasPortal ? f.access_portal : f.access_no_portal;
  return toGsm(template.replace(/\{(\w+)\}/g, (m, k: string) => values[k] ?? m));
}

function exampleMessage(f: SmsForm, hasPortal: boolean): string {
  const due = new Date();
  due.setDate(due.getDate() - 3);
  const values: Record<string, string> = {
    nombre: "Juan Perez",
    importe: "$28.000",
    facturas: "1",
    fecha_vencimiento: due.toLocaleDateString("es-AR", { day: "2-digit", month: "2-digit", year: "numeric" }),
    dias: "3",
    acceso: accessText(f, hasPortal),
    link: f.portal_url.trim() || "https://tu-dominio/invoices",
  };
  return toGsm(f.template.replace(/\{(\w+)\}/g, (m, k: string) => values[k] ?? m));
}

function parts(text: string): number {
  if (!text.length) return 0;
  return text.length <= 160 ? 1 : Math.ceil(text.length / 153);
}

function toForm(c: SmsConfig): SmsForm {
  return {
    enabled: c.enabled,
    portal_alerts: c.portal_alerts,
    server_url: c.server_url || "",
    username: c.username || "",
    password: "",
    run_hour: c.run_hour,
    start_after_days: c.start_after_days,
    repeat_days: c.repeat_days,
    max_overdue_days: c.max_overdue_days,
    weekdays_only: c.weekdays_only,
    phone_prefix: c.phone_prefix,
    template: c.template,
    portal_url: c.portal_url,
    support_whatsapp: c.support_whatsapp,
    support_email: c.support_email,
    access_portal: c.access_portal,
    access_no_portal: c.access_no_portal,
  };
}

function fmtDay(iso: string): string {
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

const hourLabel = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** En una fila, el control queda abajo aunque la ayuda ocupe más de una línea. */
const ALIGNED_FIELD = {
  style: { height: "100%", display: "flex", flexDirection: "column" as const },
  styles: { wrapper: { marginTop: "auto" } },
};

export function SmsSettings(props: { canEdit: boolean; onClose: () => void; onSaved: (c: SmsConfig) => void }) {
  const { canEdit } = props;
  const [cfg, setCfg] = useState<SmsConfig | null>(null);
  const [form, setForm] = useState<SmsForm | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [check, setCheck] = useState<{ ok: boolean; message: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const [testPhone, setTestPhone] = useState("");
  const [testHasPortal, setTestHasPortal] = useState(true);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [messages, setMessages] = useState<SmsRow[] | null>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    api.getSmsConfig()
      .then((c: SmsConfig) => { setCfg(c); setForm(toForm(c)); })
      .catch((e: unknown) => setError(formatApiError(e)));
  }, []);

  if (!cfg || !form) {
    return error ? <Alert color="red" variant="light">{error}</Alert> : <Group justify="center" p="xl"><Loader size="sm" /></Group>;
  }

  const patch = (p: Partial<SmsForm>) => setForm((f) => (f ? { ...f, ...p } : f));
  const example = exampleMessage(form, testHasPortal);
  const exampleParts = parts(example);
  const unknownVar = Array.from(form.template.matchAll(/\{([^{}]*)\}/g)).map((m) => m[1]).find((v) => !cfg.template_vars.includes(v));
  const hasCredentials = !!(form.server_url.trim() && form.username.trim() && (cfg.password_set || form.password.trim()));
  const credentialsChanged = !!form.password.trim()
    || form.server_url.trim() !== (cfg.server_url || "")
    || form.username.trim() !== (cfg.username || "");

  function insertVar(v: string) {
    if (!form) return;
    const el = textRef.current;
    const start = el?.selectionStart ?? form.template.length;
    const end = el?.selectionEnd ?? start;
    const tag = `{${v}}`;
    patch({ template: form.template.slice(0, start) + tag + form.template.slice(end) });
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(start + tag.length, start + tag.length);
    });
  }

  async function verify() {
    setChecking(true);
    setCheck(null);
    try {
      const r = await api.testSmsConnection({
        ...(form?.server_url.trim() ? { server_url: form.server_url.trim() } : {}),
        ...(form?.username.trim() ? { username: form.username.trim() } : {}),
        ...(form?.password.trim() ? { password: form.password.trim() } : {}),
      });
      setCheck({ ok: !!r.ok, message: r.message });
    } catch (e) {
      setCheck({ ok: false, message: formatApiError(e) });
    } finally {
      setChecking(false);
    }
  }

  async function sendTest() {
    if (!form) return;
    setTesting(true);
    setTestResult(null);
    try {
      const r: SmsRow = await api.sendSmsTest(testPhone, {
        template: form.template,
        portal_url: form.portal_url,
        support_whatsapp: form.support_whatsapp,
        support_email: form.support_email,
        access_portal: form.access_portal,
        access_no_portal: form.access_no_portal,
        has_portal: testHasPortal,
      });
      const ok = r.status === "SENT" || r.status === "SIMULATED";
      setTestResult({
        ok,
        message: r.status === "SENT"
          ? `SMS Gateway recibió el mensaje para ${r.phone}. El celular lo envía cuando está conectado.`
          : r.status === "SIMULATED"
            ? `Prueba simulada para ${r.phone}: "${r.body}"`
            : r.error || "No se pudo enviar el SMS.",
      });
      if (messages) void loadMessages();
    } catch (e) {
      setTestResult({ ok: false, message: formatApiError(e) });
    } finally {
      setTesting(false);
    }
  }

  async function loadPreview(): Promise<Preview | null> {
    if (!form) return null;
    setPreviewing(true);
    setError(null);
    try {
      const p: Preview = await api.getSmsPreview({
        start_after_days: form.start_after_days,
        repeat_days: form.repeat_days,
        max_overdue_days: form.max_overdue_days,
        phone_prefix: form.phone_prefix,
        template: form.template,
        portal_url: form.portal_url,
        support_whatsapp: form.support_whatsapp,
        support_email: form.support_email,
        access_portal: form.access_portal,
        access_no_portal: form.access_no_portal,
      });
      setPreview(p);
      return p;
    } catch (e) {
      setError(formatApiError(e));
      return null;
    } finally {
      setPreviewing(false);
    }
  }

  async function loadMessages() {
    try {
      const r = await api.listSmsMessages(100);
      setMessages(r.items || []);
    } catch (e) {
      setError(formatApiError(e));
    }
  }

  async function save() {
    if (!form) return;
    setError(null);
    const { password, ...rest } = form;
    try {
      const c: SmsConfig = await api.putSmsConfig({ ...rest, ...(password.trim() ? { password: password.trim() } : {}) });
      setCfg(c);
      setForm(toForm(c));
      props.onSaved(c);
      notifySuccess("Configuración de SMS guardada.");
    } catch (e) {
      setError(formatApiError(e));
    }
  }

  async function confirmSave() {
    if (!form || !cfg) return;
    let reminders: React.ReactNode = <Text size="sm">Los recordatorios de pago quedan desactivados.</Text>;
    if (form.enabled) {
      const p = await loadPreview();
      if (!p) return;
      reminders = (
        <Stack gap="xs">
          <Text size="sm">
            Los recordatorios quedan activos todos los {form.weekdays_only ? "días hábiles" : "días"} a las {hourLabel(form.run_hour)}.
          </Text>
          <Text size="sm">
            Hoy hay <b>{p.pending_count}</b> clientes para avisar ({p.sms_count} SMS). Cada uno recibe un aviso cada {form.repeat_days}{" "}
            {form.repeat_days === 1 ? "día" : "días"} mientras siga debiendo.
          </Text>
        </Stack>
      );
    }
    const message = (
      <Stack gap="xs">
        <Text size="sm">Las alertas de seguridad del portal quedan <b>{form.portal_alerts ? "activadas" : "desactivadas"}</b>.</Text>
        {reminders}
        {cfg.sending_disabled && <Text size="sm" c="dimmed">En este entorno los envíos se simulan.</Text>}
      </Stack>
    );
    setConfirm({ title: "¿Guardar configuración de SMS?", message, confirmLabel: "Guardar", onConfirm: save });
  }

  const statusTitle = cfg.enabled ? `Recordatorios a las ${hourLabel(cfg.run_hour)}` : "Recordatorios desactivados";
  const active = cfg.enabled || cfg.portal_alerts;

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      {error ? <Alert color="red" variant="light" withCloseButton onClose={() => setError(null)}>{error}</Alert> : null}
      {cfg.sending_disabled ? (
        <Alert color="violet" variant="light">
          En este entorno los SMS se simulan: quedan en el historial pero no se envían a los clientes.
        </Alert>
      ) : null}

      <Paper withBorder radius="md" p="md">
        <Group justify="space-between" align="center" gap="md">
          <Group gap="sm" wrap="nowrap" style={{ flex: "1 1 280px", minWidth: 0 }}>
            <ThemeIcon size={42} radius="xl" variant="light" color={active ? "green" : cfg.ready ? "gray" : "yellow"}>
              {cfg.ready || active ? <IconCircleCheck size={24} /> : <IconAlertTriangle size={22} />}
            </ThemeIcon>
            <Box style={{ minWidth: 0 }}>
              <Text size="sm" fw={600}>Alertas del portal {cfg.portal_alerts ? "activadas" : "desactivadas"} · {statusTitle}</Text>
              <Text size="xs" c="dimmed">
                {cfg.last_run_date
                  ? `Última cobranza (${fmtDay(cfg.last_run_date)}): ${cfg.last_run_summary ?? ""}`
                  : cfg.ready ? "SMS Gateway configurado." : "Cargá la URL del servidor, el usuario y la contraseña."}
              </Text>
            </Box>
          </Group>
          {canEdit ? (
            <Button variant="default" onClick={() => void verify()} loading={checking} disabled={!hasCredentials}>
              <Group gap={6} wrap="nowrap"><IconPlugConnected size={16} />Verificar conexión</Group>
            </Button>
          ) : null}
        </Group>
        {check ? <Alert color={check.ok ? "green" : "red"} variant="light" mt="md">{check.message}</Alert> : null}
      </Paper>

      <Tabs
        defaultValue="config"
        keepMounted={false}
        onChange={(tab) => {
          if (tab === "preview") void loadPreview();
          if (tab === "history") void loadMessages();
        }}
      >
        <Tabs.List mb="md">
          <Tabs.Tab value="config">Configuración</Tabs.Tab>
          <Tabs.Tab value="preview">Próximos recordatorios</Tabs.Tab>
          <Tabs.Tab value="history">Historial</Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="config">
          <Stack gap="md">
            <FormSection
              icon={<IconShieldLock size={20} />}
              title="Seguridad del portal"
              description="Avisa al celular registrado cuando el cliente cambia la contraseña del portal o el WiFi, solicita un reinicio, crea un reclamo o se acredita un pago del portal."
            >
              <Switch
                label="Enviar SMS por cambios en el portal"
                description="Cada cliente puede recibir avisos distintos en el día, sin repetir el mismo mensaje. No se incluyen contraseñas. Funciona aunque los recordatorios estén apagados."
                checked={form.portal_alerts}
                onChange={(e) => patch({ portal_alerts: e.currentTarget.checked })}
                disabled={!canEdit}
              />
            </FormSection>

            <FormSection
              icon={<IconCalendarTime size={20} />}
              title="Recordatorios de pago"
              description="Cada cliente con facturas vencidas recibe un SMS con el total que debe."
            >
              <Switch
                label="Enviar recordatorios automáticamente"
                checked={form.enabled}
                onChange={(e) => patch({ enabled: e.currentTarget.checked })}
                disabled={!canEdit}
              />
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <Select
                  label="Hora de envío"
                  description="Se envía dentro de las 2 horas siguientes. Si se activa más tarde, empieza al día siguiente."
                  data={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hourLabel(h) }))}
                  value={String(form.run_hour)}
                  onChange={(v) => v != null && patch({ run_hour: Number(v) })}
                  allowDeselect={false}
                  disabled={!canEdit}
                  {...ALIGNED_FIELD}
                />
                <NumberInput
                  label="Primer aviso"
                  description="Días después del vencimiento."
                  value={form.start_after_days}
                  onChange={(v) => patch({ start_after_days: Number(v) || 1 })}
                  min={1} max={90} allowDecimal={false} allowNegative={false} clampBehavior="strict"
                  disabled={!canEdit}
                  {...ALIGNED_FIELD}
                />
                <NumberInput
                  label="Repetir cada"
                  description="Días entre avisos mientras siga debiendo."
                  value={form.repeat_days}
                  onChange={(v) => patch({ repeat_days: Number(v) || 1 })}
                  min={1} max={90} allowDecimal={false} allowNegative={false} clampBehavior="strict"
                  disabled={!canEdit}
                  {...ALIGNED_FIELD}
                />
                <NumberInput
                  label="Dejar de avisar después de"
                  description="Días desde el último vencimiento. 0 = sin límite."
                  value={form.max_overdue_days}
                  onChange={(v) => patch({ max_overdue_days: Number(v) || 0 })}
                  min={0} max={3650} allowDecimal={false} allowNegative={false} clampBehavior="strict"
                  disabled={!canEdit}
                  {...ALIGNED_FIELD}
                />
              </SimpleGrid>
              <Switch
                label="Solo de lunes a viernes"
                checked={form.weekdays_only}
                onChange={(e) => patch({ weekdays_only: e.currentTarget.checked })}
                disabled={!canEdit}
              />
            </FormSection>

            <FormSection
              icon={<IconMessage size={20} />}
              title="Mensaje de cobranza"
              description="Se envía sin tildes ni emojis para que entren 160 caracteres por SMS."
            >
              <Textarea
                ref={textRef}
                label="Texto"
                value={form.template}
                onChange={(e) => patch({ template: e.currentTarget.value })}
                autosize minRows={3} maxLength={300}
                error={unknownVar !== undefined ? `El dato {${unknownVar}} no existe.` : undefined}
                disabled={!canEdit}
              />
              {canEdit ? (
                <Group gap={6}>
                  {cfg.template_vars.map((v) => (
                    <Chip key={v} size="xs" checked={false} icon={null} onClick={() => insertVar(v)}>{VAR_LABELS[v] ?? v}</Chip>
                  ))}
                </Group>
              ) : null}
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <TextInput
                  label="Link del portal"
                  description="A dónde lleva para ver las facturas."
                  value={form.portal_url}
                  onChange={(e) => patch({ portal_url: e.currentTarget.value })}
                  placeholder="https://tu-dominio/invoices"
                  maxLength={120}
                  disabled={!canEdit}
                />
                <TextInput
                  label="WhatsApp de soporte"
                  description="Para que pidan su cuenta si no tienen."
                  value={form.support_whatsapp}
                  onChange={(e) => patch({ support_whatsapp: e.currentTarget.value })}
                  maxLength={25}
                  disabled={!canEdit}
                />
                <TextInput
                  label="Email de soporte"
                  value={form.support_email}
                  onChange={(e) => patch({ support_email: e.currentTarget.value })}
                  maxLength={80}
                  disabled={!canEdit}
                />
              </SimpleGrid>
              <Textarea
                label="Cómo entrar, si tiene cuenta"
                description="Reemplaza {acceso} cuando el cliente ya tiene cuenta del portal. Podés usar {link}, {whatsapp} y {email}."
                value={form.access_portal}
                onChange={(e) => patch({ access_portal: e.currentTarget.value })}
                autosize minRows={2} maxLength={220}
                disabled={!canEdit}
              />
              <Textarea
                label="Cómo entrar, si no tiene cuenta"
                description="Reemplaza {acceso} cuando el cliente no tiene cuenta. {contacto} arma el WhatsApp o el email de soporte."
                value={form.access_no_portal}
                onChange={(e) => patch({ access_no_portal: e.currentTarget.value })}
                autosize minRows={2} maxLength={220}
                disabled={!canEdit}
              />
              {canEdit ? (
                <Group gap={6}>
                  {cfg.access_vars.map((v) => (
                    <Chip key={v} size="xs" checked={false} icon={null} onClick={() => {
                      const field = testHasPortal ? "access_portal" : "access_no_portal";
                      patch({ [field]: `${form[field]}{${v}}` });
                    }}>{ACCESS_VAR_LABELS[v] ?? v}</Chip>
                  ))}
                </Group>
              ) : null}
              <Paper radius="md" p="sm" style={{ background: "var(--mantine-color-violet-light)" }}>
                <Group justify="space-between" mb={6}>
                  <Select
                    aria-label="Ejemplo para"
                    size="xs"
                    data={[
                      { value: "portal", label: "Cliente con cuenta del portal" },
                      { value: "no-portal", label: "Cliente sin cuenta" },
                    ]}
                    value={testHasPortal ? "portal" : "no-portal"}
                    onChange={(v) => setTestHasPortal(v !== "no-portal")}
                    allowDeselect={false}
                    variant="unstyled"
                  />
                  <MutedBadge tone={exampleParts > 2 ? "yellow" : "green"} size="sm">
                    {example.length} caracteres · {exampleParts} SMS
                  </MutedBadge>
                </Group>
                <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>{example || "—"}</Text>
              </Paper>
              {canEdit ? (
                <>
                  <Group align="flex-end" gap="sm">
                    <TextInput
                      label="Enviar una prueba"
                      description={credentialsChanged ? "Guardá primero los cambios de credenciales." : "Usa los datos del ejemplo."}
                      placeholder="3644123456"
                      value={testPhone}
                      onChange={(e) => setTestPhone(e.currentTarget.value)}
                      style={{ flex: 1 }}
                    />
                    <Button
                      variant="default"
                      onClick={() => void sendTest()}
                      loading={testing}
                      disabled={!testPhone.trim() || credentialsChanged || (!cfg.ready && !cfg.sending_disabled)}
                    >
                      Enviar prueba
                    </Button>
                  </Group>
                  {testResult ? <Alert color={testResult.ok ? "green" : "red"} variant="light">{testResult.message}</Alert> : null}
                </>
              ) : null}
            </FormSection>

            <FormSection
              icon={<IconKey size={20} />}
              title="Servidor propio de SMS Gateway"
              description="En la app, usá el modo servidor privado. Connect llama a esta URL; el celular tiene que poder alcanzar el mismo servidor por HTTPS."
            >
              <TextInput
                label="URL del servidor"
                description="El dominio, o la dirección que termina en /api/3rdparty/v1. En Docker local queda http://sms-gateway:3000."
                value={form.server_url}
                onChange={(e) => patch({ server_url: e.currentTarget.value })}
                placeholder="https://sms.tu-dominio"
                maxLength={200}
                disabled={!canEdit}
              />
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <TextInput
                  label="Usuario"
                  description="El usuario que aparece en la app después de registrar el celular."
                  value={form.username}
                  onChange={(e) => patch({ username: e.currentTarget.value })}
                  maxLength={64}
                  autoComplete="off"
                  disabled={!canEdit}
                />
                <PasswordInput
                  label="Contraseña"
                  description={cfg.password_set ? "Ya está cargada. Dejala vacía para conservarla." : "La contraseña que muestra la app."}
                  value={form.password}
                  onChange={(e) => patch({ password: e.currentTarget.value })}
                  placeholder={cfg.password_set ? "•••••••• (cargada)" : ""}
                  autoComplete="new-password"
                  disabled={!canEdit}
                />
              </SimpleGrid>
              <Select
                label="Formato de los números"
                description="Se usa el primer celular cargado en el cliente. Para Argentina dejá 549. El sistema agrega el +."
                data={[
                  { value: "549", label: "549 + área + número (5493644123456)" },
                  { value: "54", label: "54 + área + número (543644123456)" },
                ]}
                value={form.phone_prefix}
                onChange={(v) => v && patch({ phone_prefix: v })}
                allowDeselect={false}
                disabled={!canEdit}
              />
            </FormSection>
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="preview">
          {previewing && !preview ? <Group justify="center" p="xl"><Loader size="sm" /></Group> : null}
          {preview ? (
            <Stack gap="md">
              <Group justify="space-between">
                <Group gap="xs">
                  <MutedBadge tone="green">{preview.pending_count} para avisar</MutedBadge>
                  <MutedBadge tone="lilac">{preview.sms_count} SMS</MutedBadge>
                  <MutedBadge tone="gray">{preview.waiting_count} avisados hace poco</MutedBadge>
                  {preview.invalid_count ? <MutedBadge tone="yellow">{preview.invalid_count} sin teléfono válido</MutedBadge> : null}
                  <Text size="xs" c="dimmed">{preview.with_portal_count} con cuenta del portal</Text>
                </Group>
                <Button variant="ghost" onClick={() => void loadPreview()} loading={previewing}>
                  <Group gap={6} wrap="nowrap"><IconRefresh size={16} />Actualizar</Group>
                </Button>
              </Group>
              <Text size="xs" c="dimmed">Calculado con los valores del formulario, aunque no los hayas guardado.</Text>
              <PreviewTable items={preview.pending} total={preview.pending_count} empty="No hay clientes para avisar hoy." />
              {preview.invalid_count ? (
                <>
                  <Text size="sm" fw={600}>Clientes sin teléfono válido</Text>
                  <PreviewTable items={preview.invalid} total={preview.invalid_count} empty="" />
                </>
              ) : null}
            </Stack>
          ) : null}
        </Tabs.Panel>

        <Tabs.Panel value="history">
          {messages == null ? <Group justify="center" p="xl"><Loader size="sm" /></Group> : messages.length === 0 ? (
            <Text size="sm" c="dimmed">Todavía no se enviaron mensajes.</Text>
          ) : (
            <ScrollArea.Autosize mah={480}>
              <Table verticalSpacing="xs" striped>
                <Table.Thead>
                  <Table.Tr><Table.Th>Fecha</Table.Th><Table.Th>Cliente</Table.Th><Table.Th>Mensaje</Table.Th><Table.Th>Estado</Table.Th></Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {messages.map((m) => {
                    const st = STATUS[m.status] ?? { label: m.status, tone: "gray" as BadgeTone };
                    return (
                      <Table.Tr key={m.id}>
                        <Table.Td style={{ whiteSpace: "nowrap" }}><Text size="xs">{fmtDateTime(m.created_at)}</Text></Table.Td>
                        <Table.Td>
                          <Text size="sm">{m.kind === "TEST" ? "Prueba" : m.client_name}</Text>
                          <Text size="xs" c="dimmed">{m.phone}</Text>
                        </Table.Td>
                        <Table.Td>
                          {m.kind === "PORTAL" && <MutedBadge tone="lilac" size="sm">Seguridad del portal</MutedBadge>}
                          <Text size="xs">{m.body}</Text>
                          {m.error ? <Text size="xs" c="red">{m.error}</Text> : null}
                        </Table.Td>
                        <Table.Td><MutedBadge tone={st.tone} size="sm">{st.label}</MutedBadge></Table.Td>
                      </Table.Tr>
                    );
                  })}
                </Table.Tbody>
              </Table>
            </ScrollArea.Autosize>
          )}
        </Tabs.Panel>
      </Tabs>

      <Group justify="space-between">
        <Button variant="ghost" onClick={props.onClose}>Cerrar</Button>
        {canEdit ? (
          <Button variant="primary" onClick={() => void confirmSave()} loading={previewing} disabled={unknownVar !== undefined}>
            Guardar configuración de SMS
          </Button>
        ) : null}
      </Group>
    </Stack>
  );
}

function PreviewTable(props: { items: PreviewItem[]; total: number; empty: string }) {
  if (!props.items.length) return props.empty ? <Text size="sm" c="dimmed">{props.empty}</Text> : null;
  return (
    <Stack gap={4}>
      <ScrollArea.Autosize mah={320}>
        <Table verticalSpacing={6} striped>
          <Table.Thead>
            <Table.Tr><Table.Th>Cliente</Table.Th><Table.Th>Teléfono</Table.Th><Table.Th>Vencido desde</Table.Th><Table.Th ta="right">Deuda</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {props.items.map((i) => (
              <Table.Tr key={i.client_id}>
                <Table.Td>
                  <Text size="sm">{i.client_name}</Text>
                  {!i.has_portal ? <Text size="xs" c="dimmed">Sin cuenta del portal</Text> : null}
                </Table.Td>
                <Table.Td><Text size="sm">{i.phone || "Sin teléfono"}</Text></Table.Td>
                <Table.Td><Text size="sm">{fmtDay(i.due_date)}</Text></Table.Td>
                <Table.Td ta="right"><Text size="sm">{fmtMoney(i.amount)}</Text></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </ScrollArea.Autosize>
      {props.total > props.items.length ? <Text size="xs" c="dimmed">Se muestran {props.items.length} de {props.total}.</Text> : null}
    </Stack>
  );
}
