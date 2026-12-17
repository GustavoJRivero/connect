import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { Button, Field, MutedBadge, type BadgeTone } from "../ui";
import { useCan } from "../auth";
import { formatApiError, formatArcaMessage } from "../format";
import { notifySuccess } from "../notify";
import { ConfirmDialog, ConfirmState } from "../components/ConfirmDialog";
import { PonPortRulesEditor } from "../components/PonPortRulesEditor";
import { ParamsTab } from "../components/AccountingParams";
import {
  ActionIcon,
  Alert,
  Stack,
  Group,
  Text,
  SegmentedControl,
  NumberInput,
  Switch,
  Radio,
  TextInput,
  LoadingOverlay,
  Box,
  Tooltip,
  SimpleGrid,
  UnstyledButton,
  Paper,
  Grid,
  PasswordInput,
  Divider,
  Modal,
  ThemeIcon,
} from "@mantine/core";
import {
  IconRefresh,
  IconCash,
  IconFileInvoice,
  IconCertificate,
  IconReceiptTax,
  IconMail,
  IconMapPin,
  IconRouter,
  IconPlugConnected,
  IconRepeat,
  IconCreditCard,
  IconCircleCheck,
  IconShieldLock,
  IconCloudUpload,
  IconBrandGoogleDrive,
  IconDatabase,
  IconPhoto,
  IconClock,
  IconCopy,
  IconCheck,
  IconPlayerPlay,
  IconKey,
  IconLink,
} from "@tabler/icons-react";

type MigrationSummary = {
  plans: number;
  servers: number;
  usuarios: number;
  clients: number;
  merged_clients: number;
  connections: number;
  skipped_connections: number;
  client_status?: Record<string, number>;
  connection_status?: Record<string, number>;
  connections_with_pon_sn?: number;
  invoices?: number;
  invoices_debt_total?: string;
  payments?: number;
  deleted_clients_with_history?: number;
};

type MigrationStatus = {
  legacy_ready?: boolean;
  legacy_usuarios?: number | null;
  legacy_servicios?: number | null;
  target_clients?: number | null;
  target_connections?: number | null;
  pending_client_emails?: number | null;
  overwritable_client_emails?: number | null;
  last_filename?: string;
  last_at?: string;
  last_summary?: MigrationSummary | null;
  safety?: SafetyStatus;
};

type SafetyStatus = {
  mikrotik_writes_disabled?: boolean;
  mikrotik_prod_hosts?: string[];
  configured_server_hosts?: string[];
  prod_host_overlap?: string[];
  servers_with_real_credentials?: number;
  staging_safe?: boolean;
};

type SaveKind = "billing" | "services" | "automation" | "issuerExtra" | "smtp" | "fiscal" | "maps" | "smartolt" | "mp" | "security" | "backup";
type SectionId =
  | "billing"
  | "services"
  | "automation"
  | "issuer"
  | "fiscal"
  | "taxes"
  | "smtp"
  | "maps"
  | "smartolt"
  | "mp"
  | "security"
  | "migration";

type BackupRunRow = {
  id: number;
  started_at?: string | null;
  finished_at?: string | null;
  status: string;
  trigger: string;
  db_bytes: number;
  files_uploaded: number;
  files_skipped: number;
  error?: string | null;
};

type BackupStatus = {
  enabled: boolean;
  run_hour: number;
  retention_days: number;
  client_id: string;
  client_secret_set: boolean;
  connected: boolean;
  folder_id: string;
  folder_name: string;
  redirect_uri: string;
  last_run?: BackupRunRow | null;
};

const SAVE_CONFIRM: Record<SaveKind, { title: string; message: string }> = {
  billing: {
    title: "¿Guardar cobranza?",
    message:
      "Se van a guardar el modo de facturación y los vencimientos. ¿Seguís?",
  },
  services: {
    title: "¿Guardar estado de servicios?",
    message: "Se va a guardar el perfil de corte Mikrotik. ¿Seguís?",
  },
  automation: {
    title: "¿Guardar automatización?",
    message:
      "Se van a guardar la generación automática de facturas y la actualización automática de servicios. ¿Seguís?",
  },
  issuerExtra: {
    title: "¿Guardar datos del emisor (PDF)?",
    message: "Se actualizarán nombre, dirección, teléfono y email que se muestran en el PDF de facturas. ¿Seguís?",
  },
  smtp: {
    title: "¿Guardar correo SMTP?",
    message: "Se guardará la configuración del servidor de salida (host, usuario, contraseña, etc.) en el servidor. ¿Seguís?",
  },
  fiscal: {
    title: "¿Guardar facturación fiscal?",
    message:
      "Se guardarán CUIT, punto de venta, ambiente y los certificados de ARCA. ¿Seguís?",
  },
  mp: {
    title: "¿Guardar Mercado Pago?",
    message: "Se guardarán el access token, la public key y la URL de webhook. ¿Seguís?",
  },
  maps: {
    title: "¿Guardar Maps?",
    message:
      "Se guardarán la URL, la API key, el webhook secret y los ajustes de reservas (cron y plazo). ¿Seguís?",
  },
  smartolt: {
    title: "¿Guardar SmartOLT?",
    message:
      "Se guardan la API y los valores que usa el instalador para autorizar y modificar ONU (VLAN, perfiles y tipo). ¿Seguís?",
  },
  security: {
    title: "¿Guardar seguridad?",
    message:
      "Se guarda si el ingreso pide código (mail o app autenticadora) y las claves de reCAPTCHA. ¿Seguís?",
  },
  backup: {
    title: "¿Guardar backup?",
    message:
      "Se guardan Client ID/Secret, la hora del backup diario y la retención de dumps. ¿Seguís?",
  },
};

const SECTIONS: { id: SectionId; label: string; hint: string }[] = [
  { id: "billing", label: "Cobranza", hint: "Ciclo y vencimientos" },
  { id: "automation", label: "Automatización", hint: "Generación de facturas y cortes" },
  { id: "services", label: "Servicios", hint: "Perfil de corte Mikrotik" },
  { id: "issuer", label: "Emisor PDF", hint: "Datos que salen en la factura" },
  { id: "fiscal", label: "ARCA", hint: "CUIT, certificados y CAE" },
  { id: "taxes", label: "Impuestos", hint: "IIBB y alícuotas de IVA" },
  { id: "mp", label: "Mercado Pago", hint: "Cobro desde el portal del cliente" },
  { id: "smtp", label: "Correo", hint: "Envío de facturas por email" },
  { id: "maps", label: "Maps", hint: "API de cobertura y reservas NAP" },
  { id: "smartolt", label: "SmartOLT", hint: "Portal del cliente e instalador" },
  { id: "security", label: "Seguridad", hint: "Código de ingreso y reCAPTCHA" },
  { id: "migration", label: "Backup y migración", hint: "Drive diario e importación legacy" },
];

const SECTION_ICONS: Record<SectionId, React.ComponentType<{ size?: number | string; stroke?: number | string }>> = {
  billing: IconCash,
  automation: IconRepeat,
  services: IconPlugConnected,
  issuer: IconFileInvoice,
  fiscal: IconCertificate,
  taxes: IconReceiptTax,
  mp: IconCreditCard,
  smtp: IconMail,
  maps: IconMapPin,
  smartolt: IconRouter,
  security: IconShieldLock,
  migration: IconCloudUpload,
};

const SECTION_LOGOS: Partial<Record<SectionId, string>> = {
  fiscal: "/brands/arca.svg",
  mp: "/brands/mercadopago.svg",
};

function BrandLogoMark({ src, alt, size = 22 }: { src: string; alt: string; size?: number }) {
  return (
    <img
      src={src}
      alt={alt}
      width={size}
      height={size}
      style={{ display: "block", objectFit: "contain", flexShrink: 0, borderRadius: 4 }}
    />
  );
}

function arcaStatusView(raw: { status: string; message: string } | null): {
  tone: BadgeTone;
  title: string;
  detail: string;
  hints: string[];
  technical?: string;
} {
  const status = String(raw?.status ?? "").toLowerCase();
  const message = (raw?.message ?? "").trim();
  if (status === "ok" || status === "ready") {
    return {
      tone: "green",
      title: "Conectado a ARCA",
      detail: message || "WSAA respondió correctamente.",
      hints: [],
    };
  }
  if (status === "error") {
    const parsed = formatArcaMessage(message);
    return { tone: "red", ...parsed };
  }
  if (status === "disabled") {
    return {
      tone: "gray",
      title: "CAE apagado",
      detail: "Podés cargar certificados igual. Se usan al activar la emisión fiscal.",
      hints: [],
    };
  }
  return {
    tone: "gray",
    title: "Sin verificar",
    detail: "Tocá Verificar para comprobar certificados y ambiente con ARCA.",
    hints: [],
  };
}

const IVA_RATES = [
  { label: "21%", value: "21" },
  { label: "10,5%", value: "10.5" },
  { label: "27%", value: "27" },
  { label: "Exento", value: "0" },
];

function normalizeIvaRate(raw: string | undefined): string {
  const n = Number(raw ?? "21");
  if (n === 10.5) return "10.5";
  if (n === 27) return "27";
  if (n === 0) return "0";
  return "21";
}

function CertUploadRow(props: {
  label: string;
  hint: string;
  filename: string;
  ready: boolean;
  pending: File | null;
  accept: string;
  uploadLabel: string;
  replaceLabel: string;
  onPick: (file: File | null) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const shown = props.pending?.name || props.filename;
  const ready = props.ready || !!props.pending;
  return (
    <Paper withBorder p="sm" radius="md">
      <input
        ref={inputRef}
        type="file"
        accept={props.accept}
        hidden
        onChange={(e) => {
          props.onPick(e.currentTarget.files?.[0] ?? null);
          e.currentTarget.value = "";
        }}
      />
      <Group justify="space-between" wrap="nowrap" align="center" gap="sm">
        <Box style={{ minWidth: 0, flex: 1 }}>
          <Text size="sm" fw={600}>{props.label}</Text>
          <Text size="xs" c="dimmed" lineClamp={1} mt={2}>
            {shown || props.hint}
          </Text>
        </Box>
        <Group gap={8} wrap="nowrap">
          <MutedBadge tone={props.pending ? "lilac" : ready ? "green" : "gray"} size="sm">
            {props.pending ? "Nuevo" : ready ? "Cargado" : "Falta"}
          </MutedBadge>
          <Button variant={ready ? "default" : "primaryLight"} onClick={() => inputRef.current?.click()}>
            {ready ? props.replaceLabel : props.uploadLabel}
          </Button>
        </Group>
      </Group>
    </Paper>
  );
}

export default function SettingsPage() {
  const canEditSettings = useCan()("settings", "edit");
  const [section, setSection] = useState<SectionId | null>(null);

  const [billing, setBilling] = useState<Record<string, string>>({});
  const [smtp, setSmtp] = useState<Record<string, string>>({});
  const [issuerExtra, setIssuerExtra] = useState<Record<string, string>>({});
  const [afip, setAfip] = useState<Record<string, string>>({});
  const [afipEnabled, setAfipEnabled] = useState(false);
  const [afipStatus, setAfipStatus] = useState<{ status: string; message: string } | null>(null);
  const [verifyingArca, setVerifyingArca] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [cuit, setCuit] = useState("");
  const [pointOfSale, setPointOfSale] = useState("");
  const [schedulerEnabled, setSchedulerEnabled] = useState(false);
  const [schedulerHour, setSchedulerHour] = useState(6);
  const [servicesEnabled, setServicesEnabled] = useState(false);
  const [cutProfile, setCutProfile] = useState("MOROSOS");
  const [mapsEnabled, setMapsEnabled] = useState(true);
  const [mapsCron, setMapsCron] = useState("0 * * * *");
  const [mapsTtl, setMapsTtl] = useState(168);
  const [mapsApi, setMapsApi] = useState({ api_base_url: "https://maps.connectsrl.ar", api_key: "", webhook_secret: "" });
  const [mapsApiKeyReady, setMapsApiKeyReady] = useState(false);
  const [mapsApiKeySource, setMapsApiKeySource] = useState("");
  const [mapsWebhookReady, setMapsWebhookReady] = useState(false);
  const [smartolt, setSmartolt] = useState({ base_url: "https://connect-ar.smartolt.com", api_key: "" });
  const [smartoltKeyReady, setSmartoltKeyReady] = useState(false);
  const [smartoltKeySource, setSmartoltKeySource] = useState("");
  const [fieldCfg, setFieldCfg] = useState({
    vlan: "100",
    upload_profile: "500M",
    download_profile: "500M",
    authorize_onu_type: "GENERIC-GPON",
    change_onu_type: "GENERIC-XGPON",
    zone: "1",
    onu_mode: "Routing",
    pon_type: "gpon",
    gpon_channel: "gpon",
    default_olt_id: "",
  });
  const [arcaCertFile, setArcaCertFile] = useState<File | null>(null);
  const [arcaKeyFile, setArcaKeyFile] = useState<File | null>(null);
  const [arcaCertReady, setArcaCertReady] = useState(false);
  const [arcaKeyReady, setArcaKeyReady] = useState(false);
  const [arcaCertName, setArcaCertName] = useState("");
  const [arcaKeyName, setArcaKeyName] = useState("");
  const [mp, setMp] = useState({ access_token: "", public_key: "", webhook_url: "", webhook_secret: "", portal_url: "" });
  const [mpTokenReady, setMpTokenReady] = useState(false);
  const [mpWebhookSecretReady, setMpWebhookSecretReady] = useState(false);
  const [mpSource, setMpSource] = useState("");
  const [mpCheckMsg, setMpCheckMsg] = useState<string | null>(null);
  const [recaptcha, setRecaptcha] = useState({ site_key: "", secret_key: "" });
  const [recaptchaSecretReady, setRecaptchaSecretReady] = useState(false);
  const [recaptchaEnabled, setRecaptchaEnabled] = useState(false);
  const [recaptchaSource, setRecaptchaSource] = useState("");
  const [loginSecondFactor, setLoginSecondFactor] = useState(true);
  const [issueDate, setIssueDate] = useState("");
  const [generating, setGenerating] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [generateResult, setGenerateResult] = useState<{ created: number; errors: unknown[] } | null>(null);
  const [updateResult, setUpdateResult] = useState<{ cut: number[]; restored: number[] } | null>(null);
  const [billingStatus, setBillingStatus] = useState<{ active_connections?: number; overdue_invoices?: number } | null>(null);
  const [migrationStatus, setMigrationStatus] = useState<MigrationStatus | null>(null);
  const [migrationFile, setMigrationFile] = useState<File | null>(null);
  const [migrationUploading, setMigrationUploading] = useState(false);
  const [migrationApplying, setMigrationApplying] = useState(false);
  const [migrationEmailsApplying, setMigrationEmailsApplying] = useState(false);
  const [migrationEmailsOverwrite, setMigrationEmailsOverwrite] = useState(false);
  const [migrationResult, setMigrationResult] = useState<MigrationSummary | null>(null);
  const migrationInputRef = useRef<HTMLInputElement>(null);
  const [backupClientId, setBackupClientId] = useState("");
  const [backupClientSecret, setBackupClientSecret] = useState("");
  const [backupSecretSet, setBackupSecretSet] = useState(false);
  const [backupEnabled, setBackupEnabled] = useState(false);
  const [backupHour, setBackupHour] = useState(3);
  const [backupRetention, setBackupRetention] = useState(14);
  const [backupConnected, setBackupConnected] = useState(false);
  const [backupFolderId, setBackupFolderId] = useState("");
  const [backupFolderName, setBackupFolderName] = useState("Connect-backups");
  const [backupRedirectUri, setBackupRedirectUri] = useState("");
  const [backupLastRun, setBackupLastRun] = useState<BackupRunRow | null>(null);
  const [backupRuns, setBackupRuns] = useState<BackupRunRow[]>([]);
  const [backupRunning, setBackupRunning] = useState(false);
  const [backupConnecting, setBackupConnecting] = useState(false);
  const [backupUriCopied, setBackupUriCopied] = useState(false);

  async function reload() {
    setError(null);
    setLoading(true);
    try {
      const res = (await api.getIssuer()) as { cuit?: string; point_of_sale?: number };
      setCuit(String(res?.cuit ?? ""));
      setPointOfSale(String(res?.point_of_sale ?? ""));

      const billRes = (await api.getSettings("billing.")) as Record<string, string>;
      const mtRes = (await api.getSettings("mikrotik.")) as Record<string, string>;
      const smtpRes = (await api.getSettings("smtp.")) as Record<string, string>;
      const issuerExtraRes = (await api.getSettings("issuer.")) as Record<string, string>;
      const afipRes = (await api.getSettings("afip.")) as Record<string, string>;
      setBilling({
        due_days: String(billRes["billing.due_days"] ?? "10"),
        mode: String(billRes["billing.mode"] ?? "GLOBAL").toUpperCase(),
        global_day: String(billRes["billing.global_day"] ?? "1"),
      });
      const schedFlag = String(billRes["billing.scheduler.enabled"] ?? "false").toLowerCase();
      const schedOn = ["1", "true", "yes", "on"].includes(schedFlag);
      setSchedulerEnabled(schedOn);
      const schedH = parseInt(String(billRes["billing.scheduler.run_hour"] ?? "6"), 10);
      setSchedulerHour(Number.isFinite(schedH) ? Math.min(23, Math.max(0, schedH)) : 6);
      setCutProfile(String(mtRes["mikrotik.cut_profile"] ?? "MOROSOS"));
      const svcRaw = billRes["billing.services.enabled"];
      if (svcRaw == null || String(svcRaw).trim() === "") {
        setServicesEnabled(schedOn);
      } else {
        setServicesEnabled(["1", "true", "yes", "on"].includes(String(svcRaw).toLowerCase()));
      }
      setSmtp({
        host: smtpRes["smtp.host"] ?? "",
        port: smtpRes["smtp.port"] ?? "587",
        user: smtpRes["smtp.user"] ?? "",
        password: smtpRes["smtp.password"] ?? "",
        from_email: smtpRes["smtp.from_email"] ?? "",
        use_tls: smtpRes["smtp.use_tls"] ?? "true",
      });
      setIssuerExtra({
        name: issuerExtraRes["issuer.name"] ?? "",
        address: issuerExtraRes["issuer.address"] ?? "",
        phone: issuerExtraRes["issuer.phone"] ?? "",
        email: issuerExtraRes["issuer.email"] ?? "",
      });
      try {
        const mpRes = (await api.getSettings("mp.")) as Record<string, string>;
        setMp({
          access_token: "",
          public_key: mpRes["mp.public_key"] ?? "",
          webhook_url: mpRes["mp.webhook_url"] ?? "",
          webhook_secret: "",
          portal_url: mpRes["mp.portal_url"] ?? "",
        });
        setMpTokenReady(String(mpRes["mp.access_token_ready"] ?? "").toLowerCase() === "true");
        setMpWebhookSecretReady(String(mpRes["mp.webhook_secret_ready"] ?? "").toLowerCase() === "true");
        setMpSource(mpRes["mp.source"] ?? "");
        setMpCheckMsg(null);
      } catch {
        setMp({ access_token: "", public_key: "", webhook_url: "", webhook_secret: "", portal_url: "" });
        setMpTokenReady(false);
        setMpWebhookSecretReady(false);
        setMpSource("");
        setMpCheckMsg(null);
      }

      try {
        const secRes = (await api.getSettings("security.")) as Record<string, string>;
        setRecaptcha({ site_key: secRes["security.recaptcha_site_key"] ?? "", secret_key: "" });
        setRecaptchaSecretReady(String(secRes["security.recaptcha_secret_ready"] ?? "").toLowerCase() === "true");
        setRecaptchaEnabled(String(secRes["security.recaptcha_enabled"] ?? "").toLowerCase() === "true");
        setRecaptchaSource(secRes["security.recaptcha_source"] ?? "");
        const factor = String(secRes["security.login_second_factor"] ?? "true").toLowerCase();
        setLoginSecondFactor(!["0", "false", "no", "off"].includes(factor));
      } catch {
        setRecaptcha({ site_key: "", secret_key: "" });
        setRecaptchaSecretReady(false);
        setRecaptchaEnabled(false);
        setRecaptchaSource("");
        setLoginSecondFactor(true);
      }

      const mapsRes = (await api.getSettings("maps.")) as Record<string, string>;
      const mapsFlag = String(mapsRes["maps.reservation.enabled"] ?? "true").toLowerCase();
      setMapsEnabled(["1", "true", "yes", "on"].includes(mapsFlag));
      setMapsCron(mapsRes["maps.reservation.cron"] ?? "0 * * * *");
      const ttl = parseInt(String(mapsRes["maps.reservation.ttl_hours"] ?? "168"), 10);
      setMapsTtl(Number.isFinite(ttl) && ttl > 0 ? ttl : 168);
      setMapsApi({
        api_base_url: mapsRes["maps.api_base_url"] ?? "https://maps.connectsrl.ar",
        api_key: "",
        webhook_secret: "",
      });
      setMapsApiKeyReady(String(mapsRes["maps.api_key_ready"] ?? "").toLowerCase() === "true");
      setMapsApiKeySource(mapsRes["maps.api_key_source"] ?? "");
      setMapsWebhookReady(String(mapsRes["maps.webhook_secret_ready"] ?? "").toLowerCase() === "true");

      const soRes = (await api.getSettings("smartolt.")) as Record<string, string>;
      setSmartolt({ base_url: soRes["smartolt.base_url"] ?? "https://connect-ar.smartolt.com", api_key: "" });
      setSmartoltKeyReady(String(soRes["smartolt.api_key_ready"] ?? "").toLowerCase() === "true");
      setSmartoltKeySource(soRes["smartolt.api_key_source"] ?? "");
      setFieldCfg({
        vlan: soRes["smartolt.vlan"] || "100",
        upload_profile: soRes["smartolt.upload_profile"] || "500M",
        download_profile: soRes["smartolt.download_profile"] || "500M",
        authorize_onu_type: soRes["smartolt.authorize_onu_type"] || "GENERIC-GPON",
        change_onu_type: soRes["smartolt.change_onu_type"] || "GENERIC-XGPON",
        zone: soRes["smartolt.zone"] || "1",
        onu_mode: soRes["smartolt.onu_mode"] || "Routing",
        pon_type: soRes["smartolt.pon_type"] || "gpon",
        gpon_channel: soRes["smartolt.gpon_channel"] || "gpon",
        default_olt_id: soRes["smartolt.default_olt_id"] || "",
      });

      const afipFlag = String(afipRes["afip.enabled"] ?? "false").toLowerCase();
      setAfipEnabled(["1", "true", "yes", "on"].includes(afipFlag));
      setAfip({
        env: String(afipRes["afip.env"] ?? "HOMOLOGACION").toUpperCase(),
        iva_percent_default: afipRes["afip.iva_percent_default"] ?? "21",
      });
      setArcaCertReady(String(afipRes["afip.cert_ready"] ?? "").toLowerCase() === "true");
      setArcaKeyReady(String(afipRes["afip.key_ready"] ?? "").toLowerCase() === "true");
      setArcaCertName(afipRes["afip.cert_filename"] ?? "");
      setArcaKeyName(afipRes["afip.key_filename"] ?? "");
      setArcaCertFile(null);
      setArcaKeyFile(null);
      try {
        const st = (await api.getBillingStatus()) as { active_connections?: number; overdue_invoices?: number };
        setBillingStatus(st);
      } catch {
        setBillingStatus(null);
      }
      try {
        const mig = (await api.getMigrationStatus()) as MigrationStatus;
        setMigrationStatus(mig);
      } catch {
        setMigrationStatus(null);
      }
      try {
        const bak = (await api.getBackupStatus()) as BackupStatus;
        setBackupClientId(bak.client_id || "");
        setBackupClientSecret("");
        setBackupSecretSet(Boolean(bak.client_secret_set));
        setBackupEnabled(Boolean(bak.enabled));
        setBackupHour(typeof bak.run_hour === "number" ? bak.run_hour : 3);
        setBackupRetention(typeof bak.retention_days === "number" ? bak.retention_days : 14);
        setBackupConnected(Boolean(bak.connected));
        setBackupFolderId(bak.folder_id || "");
        setBackupFolderName(bak.folder_name || "Connect-backups");
        setBackupRedirectUri(bak.redirect_uri || "");
        setBackupLastRun(bak.last_run || null);
        try {
          const runs = (await api.listBackupRuns(8)) as { items?: BackupRunRow[] };
          setBackupRuns(Array.isArray(runs.items) ? runs.items : []);
        } catch {
          setBackupRuns(bak.last_run ? [bak.last_run] : []);
        }
      } catch {
        setBackupConnected(false);
        setBackupLastRun(null);
        setBackupRuns([]);
      }
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    reload();
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const oauth = params.get("backup_oauth");
    if (!oauth) return;
    if (oauth === "ok") {
      notifySuccess("Google Drive conectado.", "Backup");
      setSection("migration");
      void reload();
    } else if (oauth === "error") {
      setError(params.get("message") || "No se pudo conectar Google Drive.");
      setSection("migration");
    }
    params.delete("backup_oauth");
    params.delete("message");
    const next = params.toString();
    window.history.replaceState({}, "", `${window.location.pathname}${next ? `?${next}` : ""}`);
  }, []);

  async function saveBilling() {
    setError(null);
    try {
      await api.putSettings({
        "billing.due_days": billing.due_days ?? "10",
        "billing.global_day": billing.global_day ?? "1",
        "billing.mode": "HYBRID",
      });
      notifySuccess("Cobranza guardada.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveIssuerExtra() {
    setError(null);
    setSuccess(null);
    try {
      await api.putSettings({
        "issuer.name": issuerExtra.name ?? "",
        "issuer.address": issuerExtra.address ?? "",
        "issuer.phone": issuerExtra.phone ?? "",
        "issuer.email": issuerExtra.email ?? "",
      });
      setSuccess("Datos del emisor guardados.");
      notifySuccess("Datos del emisor guardados.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveSmtp() {
    setError(null);
    setSuccess(null);
    try {
      await api.putSettings({
        "smtp.host": smtp.host ?? "",
        "smtp.port": smtp.port ?? "587",
        "smtp.user": smtp.user ?? "",
        "smtp.password": smtp.password ?? "",
        "smtp.from_email": smtp.from_email ?? "",
        "smtp.use_tls": smtp.use_tls ?? "true",
      });
      setSuccess("Configuración SMTP guardada.");
      notifySuccess("Configuración SMTP guardada.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveFacturacionFiscal() {
    setError(null);
    setSuccess(null);
    try {
      if (arcaCertFile || arcaKeyFile) {
        await api.uploadArcaCerts({ cert: arcaCertFile, key: arcaKeyFile });
      }
      await api.putIssuer({ cuit, point_of_sale: Number(pointOfSale) });
      await api.putSettings({
        "afip.enabled": afipEnabled ? "true" : "false",
        "afip.env": String(afip.env ?? "HOMOLOGACION").toUpperCase(),
        "afip.cuit": (cuit || "").trim(),
        "afip.iva_percent_default": afip.iva_percent_default ?? "21",
      });
      setSuccess("Facturación fiscal guardada (emisor + ARCA).");
      notifySuccess("Facturación fiscal guardada (emisor + ARCA).");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveServices() {
    setError(null);
    setSuccess(null);
    try {
      await api.putSettings({
        "mikrotik.cut_profile": cutProfile.trim() || "MOROSOS",
      });
      setSuccess("Estado de servicios guardado.");
      notifySuccess("Estado de servicios guardado.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveAutomation() {
    setError(null);
    setSuccess(null);
    try {
      await api.putSettings({
        "billing.scheduler.enabled": schedulerEnabled ? "true" : "false",
        "billing.scheduler.run_hour": String(schedulerHour),
        "billing.services.enabled": servicesEnabled ? "true" : "false",
      });
      setSuccess("Automatización guardada.");
      notifySuccess("Automatización guardada.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function verifyMp() {
    setMpCheckMsg(null);
    setError(null);
    try {
      const res = (await api.checkMp()) as { ok?: boolean; message?: string };
      setMpCheckMsg(res.message || (res.ok ? "Credenciales válidas." : "Credenciales inválidas."));
    } catch (e: unknown) {
      const err = e as { message?: string; data?: { message?: string } };
      setMpCheckMsg(err.data?.message || err.message || formatApiError(e));
    }
  }

  async function saveMp() {
    setError(null);
    setSuccess(null);
    try {
      const values: Record<string, string> = {
        "mp.public_key": mp.public_key.trim(),
        "mp.webhook_url": mp.webhook_url.trim(),
        "mp.portal_url": mp.portal_url.trim(),
      };
      if (mp.access_token.trim()) values["mp.access_token"] = mp.access_token.trim();
      if (mp.webhook_secret.trim()) values["mp.webhook_secret"] = mp.webhook_secret.trim();
      await api.putSettings(values);
      setSuccess("Mercado Pago guardado.");
      notifySuccess("Mercado Pago guardado.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveSecurity() {
    setError(null);
    setSuccess(null);
    try {
      const values: Record<string, string> = {
        "security.recaptcha_site_key": recaptcha.site_key.trim(),
        "security.login_second_factor": loginSecondFactor ? "true" : "false",
      };
      if (recaptcha.secret_key.trim()) values["security.recaptcha_secret_key"] = recaptcha.secret_key.trim();
      await api.putSettings(values);
      setSuccess("Seguridad guardada.");
      notifySuccess("Seguridad guardada.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveBackup() {
    setError(null);
    setSuccess(null);
    try {
      const payload: {
        enabled: boolean;
        run_hour: number;
        retention_days: number;
        client_id: string;
        client_secret?: string;
      } = {
        enabled: backupEnabled,
        run_hour: backupHour,
        retention_days: backupRetention,
        client_id: backupClientId.trim(),
      };
      if (backupClientSecret.trim()) payload.client_secret = backupClientSecret.trim();
      await api.putBackupConfig(payload);
      setSuccess("Backup guardado.");
      notifySuccess("Backup guardado.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveMaps() {
    setError(null);
    setSuccess(null);
    try {
      const values: Record<string, string> = {
        "maps.api_base_url": mapsApi.api_base_url.trim() || "https://maps.connectsrl.ar",
        "maps.reservation.enabled": mapsEnabled ? "true" : "false",
        "maps.reservation.cron": mapsCron.trim() || "0 * * * *",
        "maps.reservation.ttl_hours": String(mapsTtl || 168),
      };
      if (mapsApi.api_key.trim()) values["maps.api_key"] = mapsApi.api_key.trim();
      if (mapsApi.webhook_secret.trim()) values["maps.webhook_secret"] = mapsApi.webhook_secret.trim();
      await api.putSettings(values);
      setSuccess("Maps guardado.");
      notifySuccess("Maps guardado.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function saveSmartolt() {
    setError(null);
    setSuccess(null);
    try {
      const values: Record<string, string> = {
        "smartolt.base_url": smartolt.base_url.trim() || "https://connect-ar.smartolt.com",
        "smartolt.vlan": fieldCfg.vlan.trim() || "100",
        "smartolt.upload_profile": fieldCfg.upload_profile.trim() || "500M",
        "smartolt.download_profile": fieldCfg.download_profile.trim() || "500M",
        "smartolt.authorize_onu_type": fieldCfg.authorize_onu_type.trim() || "GENERIC-GPON",
        "smartolt.change_onu_type": fieldCfg.change_onu_type.trim() || "GENERIC-XGPON",
        "smartolt.zone": fieldCfg.zone.trim() || "1",
        "smartolt.onu_mode": fieldCfg.onu_mode.trim() || "Routing",
        "smartolt.pon_type": fieldCfg.pon_type.trim() || "gpon",
        "smartolt.gpon_channel": fieldCfg.gpon_channel.trim() || "gpon",
        "smartolt.default_olt_id": fieldCfg.default_olt_id.trim(),
      };
      if (smartolt.api_key.trim()) values["smartolt.api_key"] = smartolt.api_key.trim();
      await api.putSettings(values);
      setSuccess("SmartOLT guardado.");
      notifySuccess("SmartOLT guardado.");
      setSection(null);
      await reload();
    } catch (e: unknown) {
      setError(formatApiError(e));
    }
  }

  async function verifyArca() {
    setError(null);
    setVerifyingArca(true);
    try {
      const st = (await api.getAfipStatus()) as { status?: string; message?: string };
      setAfipStatus({
        status: String(st?.status ?? "unknown"),
        message: String(st?.message ?? ""),
      });
    } catch (e: unknown) {
      setAfipStatus({ status: "error", message: formatApiError(e) });
    } finally {
      setVerifyingArca(false);
    }
  }

  async function previewExistingMigration() {
    setError(null);
    setSuccess(null);
    setMigrationUploading(true);
    setMigrationResult(null);
    try {
      const res = (await api.previewMigration()) as { summary?: MigrationSummary };
      setMigrationStatus((prev) => ({
        ...(prev ?? {}),
        legacy_ready: true,
        last_at: new Date().toISOString(),
        last_summary: res.summary ?? null,
      }));
      notifySuccess("Backup analizado.");
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setMigrationUploading(false);
    }
  }

  async function uploadMigrationBackup() {
    if (!migrationFile) {
      setError("Seleccioná el archivo .sql del backup.");
      return;
    }
    setError(null);
    setSuccess(null);
    setMigrationUploading(true);
    setMigrationResult(null);
    try {
      const res = (await api.uploadMigrationBackup(migrationFile)) as {
        filename?: string;
        summary?: MigrationSummary;
      };
      setMigrationFile(null);
      setMigrationStatus((prev) => ({
        ...(prev ?? {}),
        legacy_ready: true,
        last_filename: res.filename ?? migrationFile.name,
        last_at: new Date().toISOString(),
        last_summary: res.summary ?? null,
      }));
      notifySuccess("Backup importado. Revisá el resumen antes de aplicar.");
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setMigrationUploading(false);
    }
  }

  function confirmApplyMigration() {
    const summary = migrationStatus?.last_summary;
    setConfirm({
      title: "¿Importar clientes desde el backup?",
      message: summary ? (
        <Stack gap={6}>
          <Text size="sm">
            Se reemplazarán clientes, conexiones, planes y servidores actuales con los datos del backup analizado.
          </Text>
          <Text size="sm" fw={600}>
            {summary.clients} clientes · {summary.connections} conexiones · {summary.plans} planes · {summary.servers} servidores
          </Text>
          <Text size="xs" c="dimmed">Esta acción no se puede deshacer y puede tardar alrededor de un minuto.</Text>
        </Stack>
      ) : (
        "Se reemplazarán clientes, conexiones, planes y servidores actuales. Esta acción no se puede deshacer."
      ),
      confirmLabel: "Importar",
      danger: true,
      onConfirm: async () => {
        setError(null);
        setSuccess(null);
        setMigrationApplying(true);
        try {
          const res = (await api.applyMigration()) as { summary?: MigrationSummary };
          setSuccess("Migración aplicada correctamente.");
          notifySuccess("Migración aplicada correctamente.");
          if (res.summary) {
            setMigrationResult(res.summary);
            setMigrationStatus((prev) => ({
              ...(prev ?? {}),
              target_clients: res.summary?.clients ?? prev?.target_clients,
              target_connections: res.summary?.connections ?? prev?.target_connections,
              last_summary: res.summary ?? prev?.last_summary ?? null,
            }));
          }
          void reload();
        } catch (e: unknown) {
          setError(formatApiError(e));
        } finally {
          setMigrationApplying(false);
        }
      },
    });
  }

  function confirmApplyMigrationEmails() {
    const pending = migrationStatus?.pending_client_emails ?? 0;
    const overwritable = migrationStatus?.overwritable_client_emails ?? 0;
    const overwrite = migrationEmailsOverwrite;
    setConfirm({
      title: "¿Cargar los emails de los clientes?",
      message: (
        <Stack gap={6}>
          <Text size="sm">
            Se cargará el email del backup en {pending} clientes que hoy no tienen uno
            {overwrite ? ` y se reemplazará en ${overwritable} que tienen otro distinto` : ""}. A partir de
            ahí el sistema les puede enviar correos.
          </Text>
          <Text size="xs" c="dimmed">
            {overwrite
              ? "Se pisan los emails cargados a mano que no coincidan con el backup."
              : "No se pisan los emails cargados a mano."}
          </Text>
        </Stack>
      ),
      confirmLabel: "Cargar emails",
      danger: true,
      onConfirm: async () => {
        setError(null);
        setSuccess(null);
        setMigrationEmailsApplying(true);
        try {
          const res = (await api.applyMigrationEmails(overwrite)) as { updated?: number };
          notifySuccess(`Emails cargados en ${res.updated ?? 0} clientes.`);
          await reload();
        } catch (e: unknown) {
          setError(formatApiError(e));
        } finally {
          setMigrationEmailsApplying(false);
        }
      },
    });
  }

  /** Configuración solo la muta un administrador; al resto ni le mostramos el botón. */
  function saveButton(kind: SaveKind, label: string) {
    if (!canEditSettings) return null;
    return <Button variant="primary" onClick={() => void confirmAndSave(kind)}>{label}</Button>;
  }

  function confirmAndSave(kind: SaveKind) {
    const copy = SAVE_CONFIRM[kind];
    setConfirm({
      title: copy.title,
      message: copy.message,
      confirmLabel: "Guardar",
      onConfirm: async () => {
        if (kind === "billing") await saveBilling();
        else if (kind === "services") await saveServices();
        else if (kind === "automation") await saveAutomation();
        else if (kind === "issuerExtra") await saveIssuerExtra();
        else if (kind === "smtp") await saveSmtp();
        else if (kind === "maps") await saveMaps();
        else if (kind === "smartolt") await saveSmartolt();
        else if (kind === "mp") await saveMp();
        else if (kind === "security") await saveSecurity();
        else if (kind === "backup") await saveBackup();
        else await saveFacturacionFiscal();
      },
    });
  }

  const current = SECTIONS.find((s) => s.id === section) ?? null;
  const arcaView = arcaStatusView(afipStatus);

  const tileSummary: Record<SectionId, { line: string; tone: "green" | "yellow" | "gray" | "red" | "lilac"; badge: string }> = {
    billing: {
      line: `Día ${billing.global_day || "1"} · vence ${billing.due_days || "10"}d`,
      tone: "lilac",
      badge: `Día ${billing.global_day || "1"}`,
    },
    automation: {
      line: [
        schedulerEnabled ? "Facturas auto" : "Facturas manual",
        servicesEnabled ? "servicios auto" : "servicios manual",
      ].join(" · "),
      tone: schedulerEnabled || servicesEnabled ? "green" : "gray",
      badge: schedulerEnabled || servicesEnabled ? `${schedulerHour}:00` : "Manual",
    },
    services: {
      line: cutProfile.trim() ? `Perfil ${cutProfile}` : "Sin perfil de corte",
      tone: cutProfile.trim() ? "lilac" : "gray",
      badge: cutProfile.trim() || "Vacío",
    },
    issuer: {
      line: issuerExtra.name?.trim() || "Sin razón social",
      tone: issuerExtra.name?.trim() ? "lilac" : "gray",
      badge: issuerExtra.name?.trim() ? "Cargado" : "Vacío",
    },
    fiscal: {
      line: cuit ? `CUIT ${cuit}${pointOfSale ? ` · PV ${pointOfSale}` : ""}` : "Sin CUIT",
      tone: afipEnabled ? (arcaCertReady && arcaKeyReady ? "green" : "yellow") : "gray",
      badge: afipEnabled
        ? (arcaCertReady && arcaKeyReady ? "Certificados listos" : "Faltan certificados")
        : "Sin CAE",
    },
    taxes: {
      line: "IIBB Chaco y alícuotas de IVA",
      tone: "lilac",
      badge: "Parámetros",
    },
    mp: {
      line: mpTokenReady && mp.public_key.trim()
        ? "Credenciales cargadas"
        : "Access token, public key y webhook",
      tone: mpTokenReady && mp.public_key.trim() ? "green" : mpTokenReady || mp.public_key.trim() ? "yellow" : "gray",
      badge: mpTokenReady && mp.public_key.trim() ? "Listo" : "No configurado",
    },
    smtp: {
      line: smtp.host?.trim() || "Sin servidor",
      tone: smtp.host?.trim() ? "green" : "gray",
      badge: smtp.host?.trim() ? (smtp.use_tls === "false" ? "Sin TLS" : "TLS") : "No configurado",
    },
    maps: {
      line: mapsApiKeyReady
        ? (mapsApiKeySource === "env" ? "API key desde el entorno" : "API key cargada")
        : "URL y API key de Connect Maps",
      tone: mapsApiKeyReady ? "green" : "gray",
      badge: mapsApiKeyReady ? (mapsEnabled ? `${mapsTtl}h` : "Manual") : "No configurado",
    },
    smartolt: {
      line: smartoltKeyReady
        ? (smartoltKeySource === "env" ? "API key desde el entorno" : "API key cargada")
        : "API, VLAN y reglas de CVLAN",
      tone: smartoltKeyReady ? "green" : "gray",
      badge: smartoltKeyReady ? "Listo" : "No configurado",
    },
    security: {
      line: loginSecondFactor
        ? recaptchaEnabled
          ? "Pide código y reCAPTCHA"
          : "Pide código por mail o app"
        : recaptchaEnabled
          ? "Solo contraseña, con reCAPTCHA"
          : "Solo contraseña",
      tone: loginSecondFactor ? "green" : "yellow",
      badge: loginSecondFactor ? "Verificación" : "Solo contraseña",
    },
    migration: {
      line: backupConnected
        ? (backupEnabled
          ? `Drive diario ${String(backupHour).padStart(2, "0")}:00`
          : "Drive conectado · backup manual")
        : (migrationStatus?.last_summary
          ? `Migración lista · ${migrationStatus.last_summary.clients} clientes`
          : "Copia a Drive e importación legacy"),
      tone: backupConnected
        ? (backupLastRun?.status === "FAILED" ? "red" : backupEnabled ? "green" : "lilac")
        : migrationStatus?.last_summary
          ? "yellow"
          : "gray",
      badge: backupConnected
        ? (backupLastRun?.status === "FAILED" ? "Falló" : backupEnabled ? "Backup activo" : "Drive OK")
        : migrationStatus?.last_summary
          ? "Migración"
          : "Sin Drive",
    },
  };

  return (
    <Stack gap="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      {error ? (
        <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}
      {success ? (
        <Alert color="green" title="Guardado" withCloseButton onClose={() => setSuccess(null)}>
          {success}
        </Alert>
      ) : null}

      <Box pos="relative">
        <LoadingOverlay visible={loading} zIndex={1} />

        <Group justify="space-between" align="center" mb="sm">
          <Text size="sm" c="dimmed">
            Abrí una tarjeta para editar. Hay que cerrar la ventana para pasar a otra sección.
          </Text>
          <Tooltip label="Recargar desde el servidor">
            <ActionIcon
              variant="subtle"
              color="gray"
              size="lg"
              onClick={() => reload()}
              disabled={loading}
              aria-label="Recargar desde el servidor"
            >
              <IconRefresh size={18} />
            </ActionIcon>
          </Tooltip>
        </Group>

        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm">
          {SECTIONS.map((s) => {
            const Icon = SECTION_ICONS[s.id];
            const logo = SECTION_LOGOS[s.id];
            const info = tileSummary[s.id];
            return (
              <UnstyledButton key={s.id} onClick={() => setSection(s.id)}>
                <Paper withBorder p="sm" radius="md" h="100%">
                  <Group gap={8} wrap="nowrap" mb={6}>
                    {logo ? <BrandLogoMark src={logo} alt="" size={22} /> : <Icon size={18} stroke={1.7} />}
                    <Text fw={600} size="sm">{s.label}</Text>
                  </Group>
                  <Text size="xs" c="dimmed" lineClamp={2} mb={8}>{info.line}</Text>
                  <MutedBadge tone={info.tone} size="sm">{info.badge}</MutedBadge>
                </Paper>
              </UnstyledButton>
            );
          })}
        </SimpleGrid>

        <Modal
          opened={section != null}
          onClose={() => setSection(null)}
          title={current ? (
            <Group gap={10} wrap="nowrap" align="center">
              {SECTION_LOGOS[current.id] ? (
                <BrandLogoMark src={SECTION_LOGOS[current.id]!} alt="" size={32} />
              ) : null}
              <div>
                <Text fw={600}>{current.label}</Text>
                <Text size="sm" c="dimmed" fw={400}>{current.hint}</Text>
              </div>
            </Group>
          ) : null}
          size={section === "fiscal" || section === "mp" || section === "migration" ? "xl" : "lg"}
          centered
          closeOnClickOutside
          closeOnEscape
        >
          {error ? (
            <Alert color="red" title="Error" withCloseButton onClose={() => setError(null)} mb="md">
              {error}
            </Alert>
          ) : null}

          {section === "billing" ? (
            <Stack gap="lg">
              <Grid>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <NumberInput
                    label="Día global de facturación"
                    value={Number(billing.global_day) || 1}
                    onChange={(v) => setBilling((b) => ({ ...b, global_day: String(v) }))}
                    min={1}
                    max={28}
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <NumberInput
                    label="Días de vencimiento"
                    value={Number(billing.due_days) || 10}
                    onChange={(v) => setBilling((b) => ({ ...b, due_days: String(v || 10) }))}
                    min={0}
                    max={90}
                  />
                </Grid.Col>
              </Grid>
              <Group justify="flex-end" mt="xs">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("billing", "Guardar cobranza")}
              </Group>
            </Stack>
          ) : null}

          {section === "automation" ? (
            <Stack gap="md">
              <Switch
                label="Generar facturas automáticamente"
                description="Corre el motor todos los días, sin reiniciar el servidor."
                checked={schedulerEnabled}
                onChange={(e) => setSchedulerEnabled(e.currentTarget.checked)}
              />
              <Switch
                label="Actualizar estado de servicios automáticamente"
                description="Revisa vencidas y corta o restaura conexiones a la misma hora."
                checked={servicesEnabled}
                onChange={(e) => setServicesEnabled(e.currentTarget.checked)}
              />
              <NumberInput
                label="Hora de ejecución (hora local)"
                description="El proceso revisa cada minuto y corre a partir de esta hora."
                value={schedulerHour}
                onChange={(v) =>
                  setSchedulerHour(typeof v === "number" && !Number.isNaN(v) ? Math.min(23, Math.max(0, v)) : 6)
                }
                min={0}
                max={23}
                disabled={!schedulerEnabled && !servicesEnabled}
                maw={220}
              />
              <Group justify="flex-end">
                {saveButton("automation", "Guardar automatización")}
              </Group>

              <Divider label="Ejecutar ahora" labelPosition="center" />

              <TextInput
                label="Fecha de emisión (opcional)"
                type="date"
                value={issueDate}
                onChange={(e) => setIssueDate(e.currentTarget.value)}
              />
              <Group>
                <Button
                  variant="primaryLight"
                  loading={generating}
                  onClick={() => {
                    const n = billingStatus?.active_connections;
                    setConfirm({
                      title: "Generar facturas del período",
                      message: `Se van a generar comprobantes para ${n != null ? `${n} conexiones activas` : "todas las conexiones activas"} (las ya facturadas se omiten). Fecha: ${issueDate || "hoy"}. Los recibos X quedan emitidos; las A/B quedan en borrador.`,
                      confirmLabel: "Generar facturas",
                      onConfirm: async () => {
                        setError(null);
                        setGenerateResult(null);
                        setGenerating(true);
                        try {
                          const payload: { issue_date?: string } = {};
                          if (issueDate) payload.issue_date = issueDate;
                          const res = (await api.generateBilling(payload)) as { created: number; errors: unknown[] };
                          setGenerateResult(res);
                          notifySuccess(`Se ${res.created === 1 ? "creó 1 factura" : `crearon ${res.created} facturas`}.`, "Facturación generada");
                          await reload();
                        } catch (e: unknown) {
                          setError(formatApiError(e));
                        } finally {
                          setGenerating(false);
                        }
                      },
                    });
                  }}
                >
                  Generar facturas
                </Button>
                <Button
                  variant="dangerLight"
                  loading={updating}
                  onClick={() => {
                    setConfirm({
                      title: "Actualizar estado de servicios",
                      message: `Se revisarán las facturas vencidas pendientes${billingStatus?.overdue_invoices != null ? ` (${billingStatus.overdue_invoices} actualmente)` : ""} y se cortarán las conexiones con deuda. Las que estén al día se restauran.`,
                      confirmLabel: "Actualizar servicios",
                      danger: true,
                      onConfirm: async () => {
                        setError(null);
                        setUpdateResult(null);
                        setUpdating(true);
                        try {
                          const res = (await api.updateServices()) as { cut: number[]; restored: number[] };
                          setUpdateResult(res);
                          notifySuccess(`Cortadas: ${res.cut.length} · Restauradas: ${res.restored.length}`, "Servicios actualizados");
                          await reload();
                        } catch (e: unknown) {
                          setError(formatApiError(e));
                        } finally {
                          setUpdating(false);
                        }
                      },
                    });
                  }}
                >
                  Actualizar servicios
                </Button>
              </Group>
              {generateResult ? (
                <Alert color={generateResult.errors.length > 0 ? "yellow" : "green"} title="Facturas">
                  <Text size="sm">Creadas: {generateResult.created}{generateResult.errors.length > 0 ? ` · Errores: ${generateResult.errors.length}` : ""}</Text>
                </Alert>
              ) : null}
              {updateResult ? (
                <Alert color="violet" title="Servicios">
                  <Text size="sm">Cortadas: {updateResult.cut.length} · Restauradas: {updateResult.restored.length}</Text>
                </Alert>
              ) : null}
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
              </Group>
            </Stack>
          ) : null}

          {section === "services" ? (
            <Stack gap="md">
              <Field
                label="Profile de corte (Mikrotik)"
                value={cutProfile}
                onChange={setCutProfile}
                placeholder="MOROSOS"
              />
              <Text size="xs" c="dimmed">
                Tiene que existir en el Mikrotik con use-ipv6=no. Ese profile mete al cliente en el address list del aviso de deuda. Al cortar, el comment del secret queda “nombre + SUSPENDIDO”; al pagar, vuelve el plan y el nombre solo.
              </Text>
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("services", "Guardar servicios")}
              </Group>
            </Stack>
          ) : null}

          {section === "issuer" ? (
            <Stack gap="md">
              <Grid>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <Field
                    label="Nombre / Razón social"
                    value={issuerExtra.name ?? ""}
                    onChange={(v) => setIssuerExtra((s) => ({ ...s, name: v }))}
                    placeholder="ej: Connect ISP S.R.L."
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <Field
                    label="Teléfono"
                    value={issuerExtra.phone ?? ""}
                    onChange={(v) => setIssuerExtra((s) => ({ ...s, phone: v }))}
                    placeholder="ej: +54 11 1234-5678"
                  />
                </Grid.Col>
                <Grid.Col span={12}>
                  <Field
                    label="Dirección"
                    value={issuerExtra.address ?? ""}
                    onChange={(v) => setIssuerExtra((s) => ({ ...s, address: v }))}
                    placeholder="ej: Av. Siempre Viva 742"
                  />
                </Grid.Col>
                <Grid.Col span={12}>
                  <Field
                    label="Email del emisor"
                    value={issuerExtra.email ?? ""}
                    onChange={(v) => setIssuerExtra((s) => ({ ...s, email: v }))}
                    placeholder="ej: admin@connectisp.com"
                  />
                </Grid.Col>
              </Grid>
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("issuerExtra", "Guardar emisor")}
              </Group>
            </Stack>
          ) : null}

          {section === "fiscal" ? (
            <Stack gap="lg">
              <Paper withBorder p="sm" radius="md">
                <Group justify="space-between" wrap="nowrap" align="flex-start">
                  <Group gap="sm" wrap="nowrap" align="flex-start">
                    <BrandLogoMark src="/brands/arca.svg" alt="ARCA" size={42} />
                    <Box>
                      <Group gap={8} mb={2}>
                        <Text size="sm" fw={600}>{arcaView.title}</Text>
                        <MutedBadge tone={arcaView.tone} size="sm">
                          {afipEnabled ? (afip.env === "PRODUCCION" ? "Producción" : "Homologación") : "Interno"}
                        </MutedBadge>
                      </Group>
                      {afipStatus?.status !== "error" ? (
                        <Text size="sm" c="dimmed" maw={480}>{arcaView.detail}</Text>
                      ) : null}
                    </Box>
                  </Group>
                  <Tooltip label="Verificar conexión con ARCA">
                    <ActionIcon
                      variant="light"
                      color="violet"
                      size="lg"
                      loading={verifyingArca}
                      onClick={() => void verifyArca()}
                      aria-label="Verificar ARCA"
                    >
                      <IconRefresh size={18} />
                    </ActionIcon>
                  </Tooltip>
                </Group>
              </Paper>

              {afipStatus?.status === "error" ? (
                <Alert color="red" variant="outline" title={arcaView.title}>
                  <Text size="sm" mb="sm">{arcaView.detail}</Text>
                  {arcaView.hints.length > 0 ? (
                    <Stack gap={6}>
                      <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.05em" }}>
                        Qué revisar
                      </Text>
                      {arcaView.hints.map((hint) => (
                        <Text key={hint} size="sm" lh={1.45}>• {hint}</Text>
                      ))}
                    </Stack>
                  ) : null}
                  {arcaView.technical ? (
                    <Text size="xs" c="dimmed" mt="md" style={{ wordBreak: "break-word" }}>
                      Detalle técnico: {arcaView.technical}
                    </Text>
                  ) : null}
                </Alert>
              ) : null}

              {afipStatus?.status === "ok" ? (
                <Alert color="teal" variant="outline" title="Conexión OK" icon={<IconCircleCheck size={18} />}>
                  <Text size="sm">{arcaView.detail}</Text>
                </Alert>
              ) : null}

              <div>
                <Text size="xs" fw={600} c="dimmed" tt="uppercase" mb={8} style={{ letterSpacing: "0.06em" }}>
                  Datos fiscales
                </Text>
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Field label="CUIT emisor" value={cuit} onChange={setCuit} placeholder="20-12345678-9" />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <Field label="Punto de venta" value={pointOfSale} onChange={setPointOfSale} placeholder="1" />
                  </Grid.Col>
                </Grid>
              </div>

              <Paper withBorder p="md" radius="md">
                <Switch
                  label="Emitir A/B con CAE"
                  description="Si está apagado, A/B/X usan numeración interna."
                  checked={afipEnabled}
                  onChange={(e) => setAfipEnabled(e.currentTarget.checked)}
                />
                <Box mt="md">
                  <Text size="sm" fw={500} mb={6}>Ambiente</Text>
                  <SegmentedControl
                    fullWidth
                    value={String(afip.env ?? "HOMOLOGACION").toUpperCase()}
                    onChange={(v) => setAfip((s) => ({ ...s, env: v }))}
                    disabled={!afipEnabled}
                    data={[
                      { label: "Homologación", value: "HOMOLOGACION" },
                      { label: "Producción", value: "PRODUCCION" },
                    ]}
                  />
                </Box>
                <Box mt="md">
                  <Text size="sm" fw={500} mb={6}>Alícuota IVA</Text>
                  <SegmentedControl
                    fullWidth
                    value={normalizeIvaRate(afip.iva_percent_default)}
                    onChange={(v) => setAfip((s) => ({ ...s, iva_percent_default: v }))}
                    disabled={!afipEnabled}
                    data={IVA_RATES}
                  />
                  <Text size="xs" c="dimmed" mt={6}>
                    Se usa al desglosar neto e IVA cuando se pide el CAE.
                  </Text>
                </Box>
              </Paper>

              <div>
                <Text size="xs" fw={600} c="dimmed" tt="uppercase" mb={8} style={{ letterSpacing: "0.06em" }}>
                  Certificados
                </Text>
                <Stack gap="sm">
                  <CertUploadRow
                    label="Certificado"
                    hint="Todavía no hay un .crt, .cer o .pem"
                    filename={arcaCertName}
                    ready={arcaCertReady}
                    pending={arcaCertFile}
                    accept=".crt,.pem,.cer"
                    uploadLabel="Subir certificado"
                    replaceLabel="Reemplazar"
                    onPick={setArcaCertFile}
                  />
                  <CertUploadRow
                    label="Clave privada"
                    hint="Todavía no hay un .key o .pem"
                    filename={arcaKeyName}
                    ready={arcaKeyReady}
                    pending={arcaKeyFile}
                    accept=".key,.pem"
                    uploadLabel="Subir clave"
                    replaceLabel="Reemplazar"
                    onPick={setArcaKeyFile}
                  />
                </Stack>
              </div>

              <Group justify="space-between" mt="xs">
                <Button variant="ghost" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("fiscal", "Guardar ARCA")}
              </Group>
            </Stack>
          ) : null}

          {section === "taxes" ? (
            <Stack gap="lg">
              <ParamsTab canEdit={canEditSettings} />
              <Group justify="flex-start">
                <Button variant="ghost" onClick={() => setSection(null)}>Cerrar</Button>
              </Group>
            </Stack>
          ) : null}

          {section === "mp" ? (
            <Stack gap="lg">
              <Paper withBorder p="sm" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start">
                  <BrandLogoMark src="/brands/mercadopago.svg" alt="Mercado Pago" size={42} />
                  <Box>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>
                        {mpTokenReady && mp.public_key.trim()
                          ? "Listo para cobrar en el portal"
                          : "Faltan credenciales"}
                      </Text>
                      <MutedBadge
                        tone={mpTokenReady && mp.public_key.trim() ? "green" : "gray"}
                        size="sm"
                      >
                        {mpTokenReady && mp.public_key.trim() ? "Listo" : "Incompleto"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      El cliente paga las facturas desde el portal. El access token no se vuelve a mostrar.
                    </Text>
                  </Box>
                </Group>
              </Paper>

              <PasswordInput
                label="Access token"
                description={
                  mpTokenReady
                    ? "Ya hay un token cargado. Dejá vacío para conservarlo, o pegá uno nuevo para reemplazarlo."
                    : "APP_USR-… de Credenciales de prueba en Mercado Pago."
                }
                value={mp.access_token}
                onChange={(e) => {
                  const value = e.currentTarget.value;
                  setMp((s) => ({ ...s, access_token: value }));
                }}
                placeholder={mpTokenReady ? "••••••••  (cargado)" : "APP_USR-…"}
              />
              <Field
                label="Public key"
                description="Tiene que ser del mismo par que el access token (misma pestaña en MP Developers)."
                value={mp.public_key}
                onChange={(v) => setMp((s) => ({ ...s, public_key: v }))}
                placeholder="APP_USR-…"
              />
              <Field
                label="URL de webhook (opcional)"
                description="Sin barra al final: con barra Mercado Pago recibe 404 y la prueba del panel falla."
                value={mp.webhook_url}
                onChange={(v) => setMp((s) => ({ ...s, webhook_url: v }))}
                placeholder="https://tu-dominio/api/webhooks/mercadopago"
              />
              <PasswordInput
                label="Firma secreta del webhook"
                description={
                  mpWebhookSecretReady
                    ? "Ya hay un secret cargado. Dejá vacío para conservarlo."
                    : "La misma clave secreta que configuraste en Webhooks de Mercado Pago. Sin esto el webhook rechaza las notificaciones."
                }
                value={mp.webhook_secret}
                onChange={(e) => {
                  const value = e.currentTarget.value;
                  setMp((s) => ({ ...s, webhook_secret: value }));
                }}
                placeholder={mpWebhookSecretReady ? "••••••••  (cargado)" : "secret-largo"}
              />
              <Field
                label="URL del portal (retorno del pago)"
                description="A dónde vuelve el cliente al terminar de pagar. Debe ser pública, no localhost."
                value={mp.portal_url}
                onChange={(v) => setMp((s) => ({ ...s, portal_url: v }))}
                placeholder="https://admin.connectsrl.ar"
              />
              <Text size="xs" c="dimmed">
                Pegá el access token y la public key <b>del mismo bloque</b> de MP Developers: si se mezclan
                una de prueba con una de producción, Mercado Pago rechaza el pago.
                {mpSource === "panel"
                  ? " En uso: las cargadas acá (tienen prioridad sobre el .env)."
                  : mpSource === "env"
                    ? " En uso: las del .env del server. Si cargás una acá, pasan a mandar estas."
                    : ""}
              </Text>
              {mpCheckMsg ? (
                <Alert
                  color={
                    mpCheckMsg.toLowerCase().includes("válid") || mpCheckMsg.toLowerCase().includes("valid")
                      ? "green"
                      : "red"
                  }
                  variant="light"
                >
                  {mpCheckMsg}
                </Alert>
              ) : null}
              <Group justify="space-between">
                <Group gap="sm">
                  <Button variant="ghost" onClick={() => setSection(null)}>Cerrar</Button>
                  <Button variant="default" onClick={() => void verifyMp()}>Verificar credenciales</Button>
                </Group>
                {saveButton("mp", "Guardar Mercado Pago")}
              </Group>
            </Stack>
          ) : null}

          {section === "smtp" ? (
            <Stack gap="md">
              <Grid>
                <Grid.Col span={{ base: 12, sm: 8 }}>
                  <Field
                    label="Host SMTP"
                    value={smtp.host ?? ""}
                    onChange={(v) => setSmtp((s) => ({ ...s, host: v }))}
                    placeholder="ej: smtp.gmail.com"
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 4 }}>
                  <Field
                    label="Puerto"
                    value={smtp.port ?? "587"}
                    onChange={(v) => setSmtp((s) => ({ ...s, port: v }))}
                    placeholder="587"
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <Field
                    label="Usuario"
                    value={smtp.user ?? ""}
                    onChange={(v) => setSmtp((s) => ({ ...s, user: v }))}
                    placeholder="ej: no-reply@connectisp.com"
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6 }}>
                  <PasswordInput
                    label="Contraseña"
                    value={smtp.password ?? ""}
                    onChange={(e) => {
                      const value = e.currentTarget.value;
                      setSmtp((s) => ({ ...s, password: value }));
                    }}
                    placeholder="••••••••"
                  />
                </Grid.Col>
                <Grid.Col span={12}>
                  <Field
                    label="Email remitente (From)"
                    value={smtp.from_email ?? ""}
                    onChange={(v) => setSmtp((s) => ({ ...s, from_email: v }))}
                    placeholder="vacío = mismo que el usuario"
                  />
                </Grid.Col>
                <Grid.Col span={12}>
                  <SegmentedControl
                    value={smtp.use_tls === "false" ? "false" : "true"}
                    onChange={(v) => setSmtp((s) => ({ ...s, use_tls: v }))}
                    data={[
                      { label: "TLS activado", value: "true" },
                      { label: "Sin TLS", value: "false" },
                    ]}
                  />
                </Grid.Col>
              </Grid>
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("smtp", "Guardar correo")}
              </Group>
            </Stack>
          ) : null}

          {section === "security" ? (
            <Stack gap="lg">
              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="violet" size={42} radius="md">
                    <IconShieldLock size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>Verificación al ingresar</Text>
                      <MutedBadge tone={loginSecondFactor ? "green" : "yellow"} size="sm">
                        {loginSecondFactor ? "Código" : "Solo contraseña"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Con esto activo, después de la contraseña se pide el código del mail o de la app
                      autenticadora. Apagalo para entrar solo con usuario y contraseña mientras prueban.
                    </Text>
                  </Box>
                </Group>
                <Switch
                  label="Pedir código al ingresar"
                  checked={loginSecondFactor}
                  disabled={!canEditSettings}
                  onChange={(e) => setLoginSecondFactor(e.currentTarget.checked)}
                />
                <Text size="xs" c="dimmed" mt="xs">
                  {canEditSettings
                    ? "Al guardarlo, el próximo ingreso ya usa la opción nueva."
                    : "Solo un administrador puede cambiar esto."}
                </Text>
              </Paper>
              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="violet" size={42} radius="md">
                    <IconShieldLock size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>reCAPTCHA v3</Text>
                      <MutedBadge tone={recaptchaEnabled ? "green" : "yellow"} size="sm">
                        {recaptchaSource === "env" ? "Desde .env" : recaptchaEnabled ? "Activo" : "Sin captcha"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Frena los intentos automatizados en el ingreso al panel y al portal. Las claves salen de
                      google.com/recaptcha/admin, creando un sitio tipo v3. La clave secreta no se vuelve a mostrar.
                    </Text>
                  </Box>
                </Group>
                <Stack gap="sm">
                  <Field
                    label="Clave del sitio"
                    description="La pública, la que usa el navegador."
                    value={recaptcha.site_key}
                    onChange={(v) => setRecaptcha((s) => ({ ...s, site_key: v }))}
                    placeholder="6Lc…"
                  />
                  <PasswordInput
                    label="Clave secreta"
                    description={
                      recaptchaSecretReady
                        ? "Ya hay una clave cargada. Dejá vacío para conservarla."
                        : "La privada, la que valida el servidor contra Google."
                    }
                    value={recaptcha.secret_key}
                    onChange={(e) => {
                      const value = e.currentTarget.value;
                      setRecaptcha((s) => ({ ...s, secret_key: value }));
                    }}
                    placeholder={recaptchaSecretReady ? "••••••••  (cargada)" : "6Lc…"}
                  />
                  <Text size="xs" c="dimmed">
                    Mientras falte alguna de las dos, el captcha no se pide.
                    {loginSecondFactor
                      ? " El ingreso sigue protegido por el código del mail o de la app, y por los límites de intentos."
                      : " La verificación por código está apagada: se entra solo con contraseña y los límites de intentos."}
                  </Text>
                </Stack>
              </Paper>
              <Group justify="flex-end">
                {saveButton("security", "Guardar seguridad")}
              </Group>
            </Stack>
          ) : null}

          {section === "maps" ? (
            <Stack gap="lg">
              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="blue" size={42} radius="md">
                    <IconMapPin size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>
                        Conexión API
                      </Text>
                      <MutedBadge tone={mapsApiKeyReady ? "green" : "gray"} size="sm">
                        {mapsApiKeySource === "env" ? "Desde .env" : mapsApiKeyReady ? "Admin" : "Sin API key"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Disponibilidad, cálculo de fibra y reserva de puertos NAP. La API key no se vuelve a mostrar.
                    </Text>
                  </Box>
                </Group>
                <Stack gap="sm">
                  <Field
                    label="URL base de la API"
                    value={mapsApi.api_base_url}
                    onChange={(v) => setMapsApi((s) => ({ ...s, api_base_url: v }))}
                    placeholder="https://maps.connectsrl.ar"
                  />
                  <PasswordInput
                    label="API key"
                    description={
                      mapsApiKeyReady
                        ? "Ya hay una key cargada. Dejá vacío para conservarla, o pegá una nueva para reemplazarla."
                        : "cmk_read_… o cmk_write_… (Write para reservar/liberar puertos)."
                    }
                    value={mapsApi.api_key}
                    onChange={(e) => {
                      const value = e.currentTarget.value;
                      setMapsApi((s) => ({ ...s, api_key: value }));
                    }}
                    placeholder={mapsApiKeyReady ? "••••••••  (cargada)" : "cmk_write_…"}
                  />
                  <PasswordInput
                    label="Webhook secret (opcional)"
                    description={
                      mapsWebhookReady
                        ? "Ya hay un secret cargado. Dejá vacío para conservarlo."
                        : "Secret compartido para POST /api/webhooks/maps/install-confirmed."
                    }
                    value={mapsApi.webhook_secret}
                    onChange={(e) => {
                      const value = e.currentTarget.value;
                      setMapsApi((s) => ({ ...s, webhook_secret: value }));
                    }}
                    placeholder={mapsWebhookReady ? "••••••••  (cargado)" : "secret-largo"}
                  />
                </Stack>
              </Paper>

              <Paper withBorder p="md" radius="md">
                <Text size="sm" fw={600} mb={4}>
                  Reservas automáticas
                </Text>
                <Text size="xs" c="dimmed" mb="md">
                  Liberación de puertos NAP cuando vence el plazo de una orden de instalación.
                </Text>
                <Stack gap="sm">
                  <Switch
                    label="Liberar automáticamente las reservas vencidas"
                    description="Al vencer, el puerto se libera en el mapa (Reservados −1 / Disponibles +1) y la orden pasa a Vencida."
                    checked={mapsEnabled}
                    onChange={(e) => setMapsEnabled(e.currentTarget.checked)}
                  />
                  <Field
                    label="Cron de ejecución (5 campos: min hora díaMes mes díaSemana)"
                    value={mapsCron}
                    onChange={setMapsCron}
                    placeholder="0 * * * *"
                  />
                  <NumberInput
                    label="Plazo de espera de la reserva (horas)"
                    description="Tiempo desde la reserva hasta que se libera el puerto."
                    value={mapsTtl}
                    onChange={(v) =>
                      setMapsTtl(typeof v === "number" && !Number.isNaN(v) && v > 0 ? v : 168)
                    }
                    min={1}
                    max={8760}
                    disabled={!mapsEnabled}
                    maw={220}
                  />
                  <Text size="xs" c="dimmed">
                    Ejemplos: <code>0 * * * *</code> cada hora · <code>*/15 * * * *</code> cada 15 min · <code>0 6 * * *</code> todos los días a las 6:00.
                  </Text>
                </Stack>
              </Paper>

              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("maps", "Guardar Maps")}
              </Group>
            </Stack>
          ) : null}

          {section === "smartolt" ? (
            <Stack gap="lg">
              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="blue" size={42} radius="md">
                    <IconRouter size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>
                        Conexión API
                      </Text>
                      <MutedBadge tone={smartoltKeyReady ? "green" : "gray"} size="sm">
                        {smartoltKeySource === "env" ? "Desde .env" : smartoltKeyReady ? "Admin" : "Sin API key"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Estado, señal, WiFi y reinicio del router en el portal del cliente. La API key no se vuelve a mostrar.
                      Abajo están los valores que usa el instalador al autorizar o modificar una ONU.
                    </Text>
                  </Box>
                </Group>
                <Stack gap="sm">
                  <Field
                    label="URL de SmartOLT"
                    value={smartolt.base_url}
                    onChange={(v) => setSmartolt((s) => ({ ...s, base_url: v }))}
                    placeholder="https://connect-ar.smartolt.com"
                  />
                  <PasswordInput
                    label="API key"
                    description={
                      smartoltKeyReady
                        ? "Ya hay una key cargada. Dejá vacío para conservarla, o pegá una nueva para reemplazarla."
                        : "Generala en SmartOLT → General → API key. Tiene que ser de lectura y escritura."
                    }
                    value={smartolt.api_key}
                    onChange={(e) => {
                      const value = e.currentTarget.value;
                      setSmartolt((s) => ({ ...s, api_key: value }));
                    }}
                    placeholder={smartoltKeyReady ? "••••••••  (cargada)" : "API key"}
                  />
                </Stack>
              </Paper>
              <Paper withBorder p="md" radius="md">
                <Text size="sm" fw={600} mb={4}>Autorización de ONU</Text>
                <Text size="xs" c="dimmed" mb="md">
                  El instalador no elige estos valores en la calle: salen de acá. La CVLAN la define la regla de la tarjeta y el puerto.
                </Text>
                <Stack gap="sm">
                  <NumberInput
                    label="VLAN"
                    description="VLAN de usuario al autorizar y al cambiar VLAN."
                    min={1}
                    max={4094}
                    value={fieldCfg.vlan === "" ? "" : Number(fieldCfg.vlan)}
                    onChange={(value) => setFieldCfg((s) => ({ ...s, vlan: String(value) }))}
                  />
                  <SimpleGrid cols={{ base: 1, sm: 2 }}>
                    <Field label="Perfil de subida" value={fieldCfg.upload_profile} onChange={(v) => setFieldCfg((s) => ({ ...s, upload_profile: v }))} />
                    <Field label="Perfil de bajada" value={fieldCfg.download_profile} onChange={(v) => setFieldCfg((s) => ({ ...s, download_profile: v }))} />
                    <Field label="Tipo al autorizar" value={fieldCfg.authorize_onu_type} onChange={(v) => setFieldCfg((s) => ({ ...s, authorize_onu_type: v }))} />
                    <Field label="Tipo para Huawei" value={fieldCfg.change_onu_type} onChange={(v) => setFieldCfg((s) => ({ ...s, change_onu_type: v }))} />
                    <Field label="Zona" value={fieldCfg.zone} onChange={(v) => setFieldCfg((s) => ({ ...s, zone: v }))} />
                    <Field label="Modo" value={fieldCfg.onu_mode} onChange={(v) => setFieldCfg((s) => ({ ...s, onu_mode: v }))} />
                    <Field label="Tipo de PON" value={fieldCfg.pon_type} onChange={(v) => setFieldCfg((s) => ({ ...s, pon_type: v }))} />
                    <Field label="Canal GPON" value={fieldCfg.gpon_channel} onChange={(v) => setFieldCfg((s) => ({ ...s, gpon_channel: v }))} />
                  </SimpleGrid>
                  <Field
                    label="OLT por defecto"
                    description="Solo si SmartOLT no informa la OLT al autorizar. Vacío si siempre viene en la respuesta."
                    value={fieldCfg.default_olt_id}
                    onChange={(v) => setFieldCfg((s) => ({ ...s, default_olt_id: v }))}
                  />
                  <PonPortRulesEditor />
                </Stack>
              </Paper>
              <Group justify="flex-end">
                <Button variant="default" onClick={() => setSection(null)}>Cerrar</Button>
                {saveButton("smartolt", "Guardar SmartOLT")}
              </Group>
            </Stack>
          ) : null}

          {section === "migration" ? (
            <Stack gap="lg">
              <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.06em" }}>
                Backup a Google Drive
              </Text>
              <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="sm">
                <Paper withBorder p="sm" radius="md">
                  <Group gap={8} wrap="nowrap" mb={4}>
                    <ThemeIcon variant="light" color="teal" size={32} radius="md">
                      <IconDatabase size={18} stroke={1.5} />
                    </ThemeIcon>
                    <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.04em" }}>Base</Text>
                  </Group>
                  <Text size="sm" fw={600}>Dump MySQL diario</Text>
                  <Text size="xs" c="dimmed">Completo, comprimido (.sql.gz)</Text>
                </Paper>
                <Paper withBorder p="sm" radius="md">
                  <Group gap={8} wrap="nowrap" mb={4}>
                    <ThemeIcon variant="light" color="orange" size={32} radius="md">
                      <IconPhoto size={18} stroke={1.5} />
                    </ThemeIcon>
                    <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.04em" }}>Fotos</Text>
                  </Group>
                  <Text size="sm" fw={600}>Caja incremental</Text>
                  <Text size="xs" c="dimmed">Solo nuevas o modificadas</Text>
                </Paper>
                <Paper withBorder p="sm" radius="md">
                  <Group gap={8} wrap="nowrap" mb={4}>
                    <ThemeIcon variant="light" color={backupConnected ? "green" : "gray"} size={32} radius="md">
                      <IconBrandGoogleDrive size={18} stroke={1.5} />
                    </ThemeIcon>
                    <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.04em" }}>Drive</Text>
                  </Group>
                  <Text size="sm" fw={600}>{backupConnected ? backupFolderName : "Sin conectar"}</Text>
                  <Text size="xs" c="dimmed">
                    {backupConnected
                      ? (backupEnabled ? `Auto ${String(backupHour).padStart(2, "0")}:00` : "Solo manual")
                      : "Falta OAuth"}
                  </Text>
                </Paper>
              </SimpleGrid>

              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="blue" size={42} radius="md">
                    <IconBrandGoogleDrive size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>Google Drive</Text>
                      <MutedBadge tone={backupConnected ? "green" : "gray"} size="sm">
                        {backupConnected ? "Conectado" : "Sin conectar"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Creá un cliente OAuth “Aplicación web” en Google Cloud y pegá acá el Client ID y el Secret.
                      No se respalda el <code>.env</code> del servidor.
                    </Text>
                  </Box>
                </Group>

                <Paper withBorder p="sm" radius="md" mb="md" bg="var(--mantine-color-gray-0)">
                  <Group gap={8} mb={6} wrap="nowrap">
                    <ThemeIcon variant="transparent" color="gray" size={22}>
                      <IconLink size={16} stroke={1.5} />
                    </ThemeIcon>
                    <Text size="xs" fw={600}>URI de redirección autorizada</Text>
                  </Group>
                  <Text size="xs" c="dimmed" mb={8}>
                    En Google Cloud → Credenciales → tu cliente OAuth, agregá exactamente esta URI:
                  </Text>
                  <Group gap={8} wrap="nowrap" align="flex-start">
                    <Text
                      size="xs"
                      ff="monospace"
                      style={{ flex: 1, wordBreak: "break-all", lineHeight: 1.45 }}
                    >
                      {backupRedirectUri || "…"}
                    </Text>
                    <ActionIcon
                      variant="light"
                      color={backupUriCopied ? "teal" : "gray"}
                      size="sm"
                      aria-label="Copiar URI"
                      onClick={async () => {
                        if (!backupRedirectUri) return;
                        try {
                          await navigator.clipboard.writeText(backupRedirectUri);
                          setBackupUriCopied(true);
                          window.setTimeout(() => setBackupUriCopied(false), 1600);
                        } catch {
                          /* ignore */
                        }
                      }}
                    >
                      {backupUriCopied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                    </ActionIcon>
                  </Group>
                </Paper>

                <Stack gap="sm">
                  <Field
                    label="Client ID"
                    value={backupClientId}
                    onChange={setBackupClientId}
                    placeholder="xxxxx.apps.googleusercontent.com"
                  />
                  <PasswordInput
                    label="Client Secret"
                    description={backupSecretSet ? "Ya hay un secret cargado. Dejá vacío para conservarlo." : "Secret del cliente OAuth web."}
                    value={backupClientSecret}
                    onChange={(e) => setBackupClientSecret(e.currentTarget.value)}
                    placeholder={backupSecretSet ? "••••••••  (cargado)" : "GOCSPX-…"}
                    leftSection={<IconKey size={14} />}
                  />
                </Stack>

                <Group justify="space-between" mt="md" wrap="wrap">
                  <Group gap="sm">
                    {backupConnected ? (
                      <Button
                        variant="default"
                        disabled={!canEditSettings}
                        onClick={() => {
                          setConfirm({
                            title: "¿Desconectar Google Drive?",
                            message: "Se borra el token. Los archivos ya subidos quedan en Drive.",
                            confirmLabel: "Desconectar",
                            danger: true,
                            onConfirm: async () => {
                              setError(null);
                              try {
                                await api.disconnectBackupDrive();
                                notifySuccess("Drive desconectado.", "Backup");
                                await reload();
                              } catch (e: unknown) {
                                setError(formatApiError(e));
                              }
                            },
                          });
                        }}
                      >
                        Desconectar
                      </Button>
                    ) : (
                      <Button
                        variant="primaryLight"
                        loading={backupConnecting}
                        disabled={!canEditSettings || !backupClientId.trim()}
                        onClick={async () => {
                          setError(null);
                          setBackupConnecting(true);
                          try {
                            if (backupClientId.trim() || backupClientSecret.trim()) {
                              await api.putBackupConfig({
                                client_id: backupClientId.trim(),
                                ...(backupClientSecret.trim() ? { client_secret: backupClientSecret.trim() } : {}),
                              });
                            }
                            const res = (await api.startBackupOAuth()) as { url?: string };
                            if (!res.url) throw new Error("No se recibió la URL de Google.");
                            window.location.href = res.url;
                          } catch (e: unknown) {
                            setError(formatApiError(e));
                            setBackupConnecting(false);
                          }
                        }}
                      >
                        <Group gap={8} wrap="nowrap">
                          <IconBrandGoogleDrive size={16} />
                          Conectar Google Drive
                        </Group>
                      </Button>
                    )}
                  </Group>
                  {backupFolderId ? (
                    <Text size="xs" c="dimmed">Carpeta · {backupFolderId.slice(0, 12)}…</Text>
                  ) : null}
                </Group>
              </Paper>

              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon variant="light" color="violet" size={42} radius="md">
                    <IconClock size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>Programación</Text>
                      <MutedBadge tone={backupEnabled ? "green" : "gray"} size="sm">
                        {backupEnabled ? `${String(backupHour).padStart(2, "0")}:00` : "Manual"}
                      </MutedBadge>
                    </Group>
                    <Text size="xs" c="dimmed">
                      Si está activo, corre una vez por día a la hora local de la app. Los dumps viejos se borran;
                      las fotos se acumulan.
                    </Text>
                  </Box>
                </Group>
                <Switch
                  label="Backup diario automático"
                  description="Misma lógica que la automatización de facturas: el hilo revisa cada minuto."
                  checked={backupEnabled}
                  onChange={(e) => setBackupEnabled(e.currentTarget.checked)}
                  disabled={!canEditSettings}
                  mb="md"
                />
                <Grid>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <NumberInput
                      label="Hora (0–23)"
                      description="Hora local de la app."
                      value={backupHour}
                      onChange={(v) =>
                        setBackupHour(typeof v === "number" && !Number.isNaN(v) ? Math.min(23, Math.max(0, v)) : 3)
                      }
                      min={0}
                      max={23}
                      disabled={!canEditSettings || !backupEnabled}
                    />
                  </Grid.Col>
                  <Grid.Col span={{ base: 12, sm: 6 }}>
                    <NumberInput
                      label="Retención dumps DB (días)"
                      description="Las fotos de caja no se borran."
                      value={backupRetention}
                      onChange={(v) =>
                        setBackupRetention(typeof v === "number" && !Number.isNaN(v) ? Math.min(365, Math.max(1, v)) : 14)
                      }
                      min={1}
                      max={365}
                      disabled={!canEditSettings}
                    />
                  </Grid.Col>
                </Grid>
              </Paper>

              <Paper withBorder p="md" radius="md">
                <Group gap="sm" wrap="nowrap" align="flex-start" mb="md">
                  <ThemeIcon
                    variant="light"
                    color={
                      backupLastRun?.status === "COMPLETED"
                        ? "teal"
                        : backupLastRun?.status === "FAILED"
                          ? "red"
                          : "gray"
                    }
                    size={42}
                    radius="md"
                  >
                    <IconCloudUpload size={22} stroke={1.5} />
                  </ThemeIcon>
                  <Box style={{ flex: 1 }}>
                    <Group gap={8} mb={2}>
                      <Text size="sm" fw={600}>Última corrida</Text>
                      {backupLastRun ? (
                        <MutedBadge
                          tone={
                            backupLastRun.status === "COMPLETED"
                              ? "green"
                              : backupLastRun.status === "FAILED"
                                ? "red"
                                : "lilac"
                          }
                          size="sm"
                        >
                          {backupLastRun.status}
                        </MutedBadge>
                      ) : (
                        <MutedBadge tone="gray" size="sm">Sin corridas</MutedBadge>
                      )}
                    </Group>
                    {backupLastRun ? (
                      <Text size="xs" c="dimmed">
                        {backupLastRun.trigger === "MANUAL" ? "Manual" : "Programado"}
                        {" · "}
                        DB {Math.max(1, Math.round((backupLastRun.db_bytes || 0) / 1024))} KB
                        {" · "}
                        {backupLastRun.files_uploaded} subidos · {backupLastRun.files_skipped} omitidos
                      </Text>
                    ) : (
                      <Text size="xs" c="dimmed">Todavía no se ejecutó ningún backup.</Text>
                    )}
                    {backupLastRun?.error ? (
                      <Text size="xs" c="red" mt={6}>{backupLastRun.error}</Text>
                    ) : null}
                  </Box>
                </Group>
                <Button
                  variant="primary"
                  loading={backupRunning}
                  disabled={!canEditSettings || !backupConnected}
                  onClick={() => {
                    setConfirm({
                      title: "¿Ejecutar backup ahora?",
                      message: "Se hace dump de MySQL y se sincronizan las fotos nuevas/modificadas a Drive.",
                      confirmLabel: "Ejecutar",
                      onConfirm: async () => {
                        setError(null);
                        setBackupRunning(true);
                        try {
                          const res = (await api.runBackupNow()) as { run?: BackupRunRow };
                          if (res.run) setBackupLastRun(res.run);
                          notifySuccess("Backup completado.", "Backup");
                          await reload();
                        } catch (e: unknown) {
                          setError(formatApiError(e));
                          await reload();
                        } finally {
                          setBackupRunning(false);
                        }
                      },
                    });
                  }}
                >
                  <Group gap={8} wrap="nowrap">
                    <IconPlayerPlay size={16} />
                    Ejecutar ahora
                  </Group>
                </Button>
                {backupRuns.length > 1 ? (
                  <Stack gap={6} mt="md">
                    <Text size="xs" fw={600} c="dimmed" tt="uppercase" style={{ letterSpacing: "0.06em" }}>
                      Historial
                    </Text>
                    {backupRuns.slice(0, 5).map((r) => (
                      <Group key={r.id} justify="space-between" wrap="nowrap" gap="sm">
                        <Group gap={8} wrap="nowrap">
                          <MutedBadge
                            tone={r.status === "COMPLETED" ? "green" : r.status === "FAILED" ? "red" : "lilac"}
                            size="sm"
                          >
                            {r.status === "COMPLETED" ? "OK" : r.status === "FAILED" ? "Error" : r.status}
                          </MutedBadge>
                          <Text size="sm">#{r.id} · {r.trigger === "MANUAL" ? "Manual" : "Auto"}</Text>
                        </Group>
                        <Text size="xs" c="dimmed">
                          ↑{r.files_uploaded} / skip {r.files_skipped}
                        </Text>
                      </Group>
                    ))}
                  </Stack>
                ) : null}
              </Paper>

              <Group justify="flex-end">
                {saveButton("backup", "Guardar backup")}
              </Group>

              <Divider
                label="Migración desde MikroWisp (una sola vez)"
                labelPosition="center"
              />

              {migrationResult ? (
                <Alert
                  color="green"
                  variant="light"
                  title="Migración aplicada"
                  withCloseButton
                  onClose={() => setMigrationResult(null)}
                >
                  Se importaron {migrationResult.clients + (migrationResult.deleted_clients_with_history ?? 0)} clientes,{" "}
                  {migrationResult.connections} conexiones, {migrationResult.invoices ?? 0} facturas y{" "}
                  {migrationResult.payments ?? 0} pagos.
                </Alert>
              ) : null}
              {migrationStatus?.safety?.mikrotik_writes_disabled ? (
                <Alert color="teal" variant="light" title="Mikrotik protegido en este entorno">
                  Las escrituras al router están bloqueadas (MIKROTIK_WRITES_DISABLED).
                  Podés migrar la base sin riesgo de cortar, restaurar ni modificar usuarios PPPoE en producción.
                </Alert>
              ) : (
                <Alert color="red" variant="light" title="Mikrotik sin bloqueo de escrituras">
                  Este entorno puede modificar el router de producción si hay credenciales API cargadas
                  o si corrés cortes/restauraciones. Activá MIKROTIK_WRITES_DISABLED=true en staging antes de importar.
                </Alert>
              )}

              {(migrationStatus?.safety?.prod_host_overlap?.length ?? 0) > 0 ? (
                <Alert color="red" variant="outline" title="Servidores apuntando a producción">
                  Los hosts {migrationStatus!.safety!.prod_host_overlap!.join(", ")} coinciden con MIKROTIK_PROD_HOSTS.
                  No cargues credenciales reales ni actives servicios automáticos hasta estar en producción.
                </Alert>
              ) : null}

              {(migrationStatus?.safety?.servers_with_real_credentials ?? 0) > 0
              && !migrationStatus?.safety?.mikrotik_writes_disabled ? (
                <Alert color="orange" variant="light" title="Credenciales Mikrotik cargadas">
                  Hay {migrationStatus!.safety!.servers_with_real_credentials} servidor(es) con usuario/clave distinto de CONFIGURAR.
                  Cualquier sync puede impactar clientes reales en el router.
                </Alert>
              ) : null}

              <Alert color="orange" variant="light" title="Operación destructiva">
                Importar reemplaza clientes, conexiones, planes y servidores Mikrotik actuales.
                No migra facturas ni pagos (Fase 1). Hacé un respaldo antes de continuar.
              </Alert>

              <Paper withBorder p="sm" radius="md">
                <input
                  ref={migrationInputRef}
                  type="file"
                  accept=".sql"
                  hidden
                  onChange={(e) => {
                    setMigrationFile(e.currentTarget.files?.[0] ?? null);
                    e.currentTarget.value = "";
                  }}
                />
                <Group justify="space-between" wrap="nowrap" align="center" gap="sm">
                  <Box style={{ minWidth: 0, flex: 1 }}>
                    <Text size="sm" fw={600}>Backup MikroWisp / Mikrowisp</Text>
                    <Text size="xs" c="dimmed" lineClamp={1} mt={2}>
                      {migrationFile?.name
                        || migrationStatus?.last_filename
                        || "Archivo .sql del sistema anterior (puede tardar varios minutos)"}
                    </Text>
                  </Box>
                  <Group gap={8} wrap="nowrap">
                    <MutedBadge tone={migrationFile ? "lilac" : migrationStatus?.last_summary ? "green" : "gray"} size="sm">
                      {migrationFile ? "Listo para subir" : migrationStatus?.last_summary ? "Analizado" : "Sin archivo"}
                    </MutedBadge>
                    <Button variant="default" onClick={() => migrationInputRef.current?.click()}>
                      Elegir archivo
                    </Button>
                    <Button
                      variant="primaryLight"
                      loading={migrationUploading}
                      disabled={!migrationFile}
                      onClick={() => void uploadMigrationBackup()}
                    >
                      Subir y analizar
                    </Button>
                    {!migrationFile && migrationStatus?.legacy_ready && !migrationStatus?.last_summary ? (
                      <Button
                        variant="default"
                        loading={migrationUploading}
                        onClick={() => void previewExistingMigration()}
                      >
                        Analizar cargado
                      </Button>
                    ) : null}
                  </Group>
                </Group>
              </Paper>

              {migrationStatus?.last_summary ? (
                <Paper withBorder p="md" radius="md">
                  <Text size="xs" fw={600} c="dimmed" tt="uppercase" mb="sm" style={{ letterSpacing: "0.06em" }}>
                    Resumen del backup
                  </Text>
                  <SimpleGrid cols={{ base: 2, sm: 3, md: 6 }} spacing="sm">
                    <Box>
                      <Text size="xs" c="dimmed">Clientes</Text>
                      <Text fw={600}>{migrationStatus.last_summary.clients}</Text>
                    </Box>
                    <Box>
                      <Text size="xs" c="dimmed">Conexiones</Text>
                      <Text fw={600}>{migrationStatus.last_summary.connections}</Text>
                    </Box>
                    <Box>
                      <Text size="xs" c="dimmed">Planes</Text>
                      <Text fw={600}>{migrationStatus.last_summary.plans}</Text>
                    </Box>
                    <Box>
                      <Text size="xs" c="dimmed">Servidores</Text>
                      <Text fw={600}>{migrationStatus.last_summary.servers}</Text>
                    </Box>
                    <Box>
                      <Text size="xs" c="dimmed">Facturas</Text>
                      <Text fw={600}>{migrationStatus.last_summary.invoices ?? "-"}</Text>
                    </Box>
                    <Box>
                      <Text size="xs" c="dimmed">Pagos</Text>
                      <Text fw={600}>{migrationStatus.last_summary.payments ?? "-"}</Text>
                    </Box>
                  </SimpleGrid>
                  <Text size="xs" c="dimmed" mt="sm">
                    Usuarios en origen: {migrationStatus.last_summary.usuarios}
                    {migrationStatus.last_summary.merged_clients > 0
                      ? ` · unificados por documento: ${migrationStatus.last_summary.merged_clients}`
                      : ""}
                    {migrationStatus.last_summary.skipped_connections > 0
                      ? ` · conexiones omitidas: ${migrationStatus.last_summary.skipped_connections}`
                      : ""}
                    {migrationStatus.last_summary.deleted_clients_with_history
                      ? ` · clientes eliminados con historial: ${migrationStatus.last_summary.deleted_clients_with_history}`
                      : ""}
                    {migrationStatus.last_summary.invoices_debt_total
                      ? ` · deuda pendiente: $${migrationStatus.last_summary.invoices_debt_total}`
                      : ""}
                  </Text>
                  {migrationStatus.last_at ? (
                    <Text size="xs" c="dimmed" mt={4}>Analizado: {migrationStatus.last_at}</Text>
                  ) : null}
                </Paper>
              ) : null}

              {migrationStatus?.target_clients != null ? (
                <Text size="sm" c="dimmed">
                  Connect hoy: {migrationStatus.target_clients} clientes · {migrationStatus.target_connections ?? 0} conexiones
                </Text>
              ) : null}

              {migrationStatus?.pending_client_emails != null ? (() => {
                const pendingEmails = migrationStatus.pending_client_emails ?? 0;
                const differentEmails = migrationStatus.overwritable_client_emails ?? 0;
                const emailsToLoad = pendingEmails + (migrationEmailsOverwrite ? differentEmails : 0);
                return (
                  <Paper withBorder p="md" radius="md">
                    <Text size="xs" fw={600} c="dimmed" tt="uppercase" mb={4} style={{ letterSpacing: "0.06em" }}>
                      Emails de clientes
                    </Text>
                    <Text size="sm" mb="sm">
                      La importación no carga los emails, para no enviarles correos a todos de golpe.
                      Cargalos desde acá cuando estés listo.
                    </Text>
                    <Radio.Group
                      value={migrationEmailsOverwrite ? "replace" : "missing"}
                      onChange={(v) => setMigrationEmailsOverwrite(v === "replace")}
                    >
                      <Stack gap={6}>
                        <Radio value="missing" label={`Solo a los clientes que no tienen email (${pendingEmails})`} />
                        <Radio
                          value="replace"
                          disabled={!differentEmails}
                          label={`Además, reemplazar los emails que no coinciden con el backup (${differentEmails})`}
                        />
                      </Stack>
                    </Radio.Group>
                    <Group justify="space-between" mt="sm">
                      <Text size="xs" c="dimmed">
                        {emailsToLoad ? "" : "Todos los clientes ya tienen el email del backup."}
                      </Text>
                      <Button
                        variant="secondary"
                        loading={migrationEmailsApplying}
                        disabled={migrationApplying || migrationUploading || !emailsToLoad}
                        onClick={confirmApplyMigrationEmails}
                      >
                        Cargar {emailsToLoad} emails
                      </Button>
                    </Group>
                  </Paper>
                );
              })() : null}

              <Group justify="space-between" mt="xs">
                <Button variant="ghost" onClick={() => setSection(null)}>Cerrar</Button>
                <Button
                  variant="danger"
                  loading={migrationApplying}
                  disabled={!migrationStatus?.last_summary || migrationUploading}
                  onClick={confirmApplyMigration}
                >
                  Importar a Connect
                </Button>
              </Group>
            </Stack>
          ) : null}
        </Modal>
      </Box>
    </Stack>
  );
}
