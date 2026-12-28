import React from "react";
import { Alert, Box, Divider, Group, NumberInput, Paper, PasswordInput, SimpleGrid, Stack, Text, ThemeIcon } from "@mantine/core";
import { IconAlertTriangle, IconCircleCheck, IconKey, IconPercentage, IconPlugConnected, IconWebhook } from "@tabler/icons-react";
import { Button, Field, MutedBadge } from "../ui";
import { fmtMoney } from "../format";
import { FormSection } from "./FormSection";

export const MP_FEE_MAX_PERCENT = 50;
const EXAMPLE_AMOUNT = 10000;

export type MpForm = {
  access_token: string;
  public_key: string;
  webhook_url: string;
  webhook_secret: string;
  portal_url: string;
  fee_percent: number;
};

export type MpCheck = { ok: boolean; message: string };

function AmountRow(props: { label: string; value: number; strong?: boolean }) {
  return (
    <Group justify="space-between" wrap="nowrap" gap="sm">
      <Text size="sm" c={props.strong ? undefined : "dimmed"} fw={props.strong ? 600 : undefined}>{props.label}</Text>
      <Text size="sm" fw={props.strong ? 700 : 500} c={props.strong ? "violet" : undefined}>{fmtMoney(props.value)}</Text>
    </Group>
  );
}

export function MercadoPagoSettings(props: {
  form: MpForm;
  onChange: (patch: Partial<MpForm>) => void;
  tokenReady: boolean;
  webhookSecretReady: boolean;
  source: string;
  check: MpCheck | null;
  checking: boolean;
  canEdit: boolean;
  onVerify: () => void;
  onClose: () => void;
  saveButton: React.ReactNode;
}) {
  const { form, onChange } = props;
  const ready = props.tokenReady && !!form.public_key.trim();
  const fee = Math.round(EXAMPLE_AMOUNT * form.fee_percent) / 100;

  return (
    <Stack gap="md">
      <Paper withBorder radius="md" p="md">
        <Group justify="space-between" align="center" gap="md">
          <Group gap="sm" wrap="nowrap" style={{ flex: "1 1 280px", minWidth: 0 }}>
            <ThemeIcon size={42} radius="xl" variant="light" color={ready ? "green" : "yellow"}>
              {ready ? <IconCircleCheck size={24} /> : <IconAlertTriangle size={22} />}
            </ThemeIcon>
            <Box style={{ minWidth: 0 }}>
              <Group gap={8} mb={2}>
                <Text size="sm" fw={600}>{ready ? "Listo para cobrar en el portal" : "Faltan credenciales"}</Text>
                <MutedBadge tone={form.fee_percent > 0 ? "lilac" : "gray"} size="sm">
                  {form.fee_percent > 0 ? `Comisión ${form.fee_percent.toLocaleString("es-AR")}%` : "Sin comisión"}
                </MutedBadge>
              </Group>
              <Text size="xs" c="dimmed">
                {ready
                  ? props.source === "env"
                    ? "Usa las credenciales del .env del servidor."
                    : "Usa las credenciales cargadas en este panel."
                  : "Cargá el access token y la public key para habilitar el pago online."}
              </Text>
            </Box>
          </Group>
          <Button variant="default" onClick={props.onVerify} loading={props.checking} disabled={!ready}>
            <Group gap={6} wrap="nowrap"><IconPlugConnected size={16} />Verificar conexión</Group>
          </Button>
        </Group>
        {props.check ? (
          <Alert color={props.check.ok ? "green" : "red"} variant="light" mt="md">{props.check.message}</Alert>
        ) : null}
      </Paper>

      <FormSection
        icon={<IconPercentage size={20} />}
        title="Comisión a cargo del cliente"
        description="Se suma al total cuando el cliente paga con Mercado Pago desde el portal."
      >
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="lg">
          <NumberInput
            label="Porcentaje"
            description="Con 0% el cliente paga solo la factura."
            value={form.fee_percent}
            onChange={(v) => onChange({ fee_percent: Number(v) || 0 })}
            min={0}
            max={MP_FEE_MAX_PERCENT}
            step={0.5}
            decimalScale={2}
            decimalSeparator=","
            allowNegative={false}
            clampBehavior="strict"
            suffix="%"
            disabled={!props.canEdit}
          />
          <Paper radius="md" p="sm" style={{ background: "var(--mantine-color-violet-light)" }}>
            <Text size="xs" c="dimmed" mb={6}>Ejemplo de lo que ve el cliente</Text>
            <Stack gap={4}>
              <AmountRow label="Factura" value={EXAMPLE_AMOUNT} />
              <AmountRow label="Comisión Mercado Pago" value={fee} />
              <Divider my={2} />
              <AmountRow label="Total a pagar" value={EXAMPLE_AMOUNT + fee} strong />
            </Stack>
          </Paper>
        </SimpleGrid>
        <Text size="xs" c="dimmed">
          A la factura se le imputa solo su importe. La comisión queda anotada en el pago y no genera saldo a favor.
        </Text>
      </FormSection>

      <FormSection
        icon={<IconKey size={20} />}
        title="Credenciales"
        description="Copiá las dos del mismo bloque en Mercado Pago Developers. No mezcles prueba con producción."
      >
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <PasswordInput
            label="Access token"
            description={props.tokenReady ? "Ya está cargado. Dejalo vacío para conservarlo." : "Empieza con APP_USR-"}
            value={form.access_token}
            onChange={(e) => onChange({ access_token: e.currentTarget.value })}
            placeholder={props.tokenReady ? "•••••••• (cargado)" : "APP_USR-…"}
            autoComplete="new-password"
          />
          <Field
            label="Public key"
            description="Del mismo par que el access token."
            value={form.public_key}
            onChange={(v) => onChange({ public_key: v })}
            placeholder="APP_USR-…"
          />
        </SimpleGrid>
        {props.source === "env" ? (
          <Text size="xs" c="dimmed">Si cargás credenciales acá, reemplazan a las del .env: completá las dos.</Text>
        ) : null}
      </FormSection>

      <FormSection
        icon={<IconWebhook size={20} />}
        title="Avisos y retorno del pago"
        description="Cómo se entera el sistema de un pago y a dónde vuelve el cliente."
      >
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Field
            label="URL de webhook (opcional)"
            description="Sin barra al final."
            value={form.webhook_url}
            onChange={(v) => onChange({ webhook_url: v })}
            placeholder="https://tu-dominio/api/webhooks/mercadopago"
          />
          <PasswordInput
            label="Firma secreta del webhook"
            description={props.webhookSecretReady ? "Ya está cargada. Dejala vacía para conservarla." : "Sin la firma se rechazan los avisos."}
            value={form.webhook_secret}
            onChange={(e) => onChange({ webhook_secret: e.currentTarget.value })}
            placeholder={props.webhookSecretReady ? "•••••••• (cargada)" : "Clave de Webhooks"}
            autoComplete="new-password"
          />
        </SimpleGrid>
        <Field
          label="URL del portal"
          description="A dónde vuelve el cliente al terminar de pagar. Tiene que ser pública, no localhost."
          value={form.portal_url}
          onChange={(v) => onChange({ portal_url: v })}
          placeholder="https://tu-dominio"
        />
      </FormSection>

      <Group justify="space-between">
        <Button variant="ghost" onClick={props.onClose}>Cerrar</Button>
        {props.saveButton}
      </Group>
    </Stack>
  );
}
