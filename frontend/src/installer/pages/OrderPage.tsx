import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, Anchor, Button as ActionButton, Modal, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import {
  IconAntennaBars5,
  IconBrandWhatsapp,
  IconCheck,
  IconCircleCheck,
  IconMapPin,
  IconPlugConnected,
  IconRefresh,
  IconTrash,
} from "@tabler/icons-react";
import { fmtDateTime } from "../../datetime";
import { formatApiError } from "../../format";
import { notifySuccess } from "../../notify";
import { Button, MutedBadge, installationStatusTone } from "../../ui";
import { installerApi, InstallerOrder } from "../api";
import { SignaturePad } from "../SignaturePad";

const TOOLS = [
  { action: "consultar", label: "Consultar", icon: IconAntennaBars5 },
  { action: "autorizar", label: "Autorizar", icon: IconPlugConnected },
  { action: "vlan", label: "VLAN", icon: IconRefresh },
  { action: "tipo", label: "Tipo Huawei", icon: IconAntennaBars5 },
  { action: "eliminar", label: "Eliminar", icon: IconTrash },
];

function mapsHref(order: InstallerOrder): string | null {
  const url = order.location_url || "";
  if (/^https?:\/\//i.test(url)) return url;
  const lat = Number(order.latitude);
  const lng = Number(order.longitude);
  if (Number.isFinite(lat) && Number.isFinite(lng)) return `https://www.google.com/maps?q=${lat},${lng}`;
  const match = url.match(/(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)/);
  if (!match) return null;
  return `https://www.google.com/maps?q=${match[1]},${match[2]}`;
}

function whatsappHref(phone?: string | null): string | null {
  let digits = String(phone ?? "").replace(/\D/g, "");
  if (!digits) return null;
  if (digits.startsWith("0")) digits = digits.slice(1);
  if (!digits.startsWith("54")) digits = `54${digits}`;
  if (digits.startsWith("54") && !digits.startsWith("549")) digits = `549${digits.slice(2)}`;
  return `https://wa.me/${digits}`;
}

export function OrderPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const orderId = Number(id);
  const [order, setOrder] = useState<InstallerOrder | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [signature, setSignature] = useState<string | null>(null);

  useEffect(() => {
    if (!Number.isFinite(orderId)) return;
    let alive = true;
    installerApi
      .order(orderId)
      .then((row) => {
        if (alive) setOrder(row);
      })
      .catch((e) => {
        if (alive) setError(formatApiError(e));
      });
    return () => {
      alive = false;
    };
  }, [orderId]);

  function openClose() {
    setSignature(null);
    setConfirmOpen(true);
  }

  async function closeOrder() {
    if (!order || !signature) return;
    setClosing(true);
    try {
      const next = await installerApi.close(order.id, signature);
      setOrder(next);
      setConfirmOpen(false);
      notifySuccess("Listo. El cliente firmó el conforme.");
    } catch (e) {
      setError(formatApiError(e));
    } finally {
      setClosing(false);
    }
  }

  if (error && !order) {
    return (
      <Stack>
        <Alert color="red" variant="light">{error}</Alert>
        <Button variant="default" onClick={() => navigate("/")}>Volver</Button>
      </Stack>
    );
  }

  if (!order) {
    return <div className="portal-skel" style={{ height: 220 }} />;
  }

  const map = mapsHref(order);
  const whatsapp = whatsappHref(order.client_phone);
  const sn = order.pon_sn || "";
  const toolQuery = `sn=${encodeURIComponent(sn)}&order=${order.id}`;

  return (
    <Stack gap="md">
      <div className="installer-head">
        <div>
          <Anchor component={Link} to="/" size="sm" c="dimmed">Órdenes</Anchor>
          <Title order={2} mt={4}>{order.client_name || `Orden #${order.id}`}</Title>
          <div className="installer-name-row" style={{ justifyContent: "flex-start", marginTop: 8 }}>
            <MutedBadge tone={installationStatusTone(order.status)}>
              {order.status === "RESERVADO" ? "Reservada" : order.status === "INSTALADA" ? "Cerrada" : order.status}
            </MutedBadge>
            {order.status === "INSTALADA" ? <IconCircleCheck size={22} color="var(--mantine-color-teal-5)" aria-label="Cerrada" /> : null}
          </div>
        </div>
        {order.status === "RESERVADO" ? (
          <ActionButton className="inst-close" variant="filled" size="sm" leftSection={<IconCheck size={18} />} onClick={openClose}>
            Completar conexión
          </ActionButton>
        ) : null}
      </div>

      {error ? <Alert color="red" variant="light">{error}</Alert> : null}

      <div className="portal-tile" style={{ minHeight: 0 }}>
        <dl className="installer-kv">
          <dt>Domicilio</dt>
          <dd>{order.service_address || "—"}</dd>
          <dt>Plan</dt>
          <dd>{order.plan_profile || "—"}</dd>
          <dt>NAP</dt>
          <dd>{order.nap_name || "—"}</dd>
          <dt>Fibra</dt>
          <dd>{order.fiber_meters ? `${order.fiber_meters} m` : "—"}</dd>
          <dt>Servidor</dt>
          <dd>{order.server_name || "—"}</dd>
          <dt>Serial</dt>
          <dd>{order.pon_sn || "Sin cargar"}</dd>
          {order.status === "RESERVADO" ? (
            <>
              <dt>Vence</dt>
              <dd>{order.expires_at ? fmtDateTime(order.expires_at) : "—"}</dd>
            </>
          ) : null}
        </dl>
        {order.notes ? <Text size="sm" mt="sm">{order.notes}</Text> : null}
      </div>

      {map || whatsapp ? (
        <SimpleGrid cols={map && whatsapp ? 2 : 1} spacing="sm">
          {map ? (
            <ActionButton className="inst-go" component="a" href={map} target="_blank" rel="noreferrer" variant="filled" size="md" fullWidth leftSection={<IconMapPin size={18} />}>
              Cómo llegar
            </ActionButton>
          ) : null}
          {whatsapp ? (
            <ActionButton className="inst-wa" component="a" href={whatsapp} target="_blank" rel="noreferrer" variant="filled" size="md" fullWidth leftSection={<IconBrandWhatsapp size={18} />}>
              WhatsApp
            </ActionButton>
          ) : null}
        </SimpleGrid>
      ) : null}

      {order.client_signature ? (
        <div className="inst-sign-wrap">
          <Text size="sm" fw={600} mb={6}>Conforme del cliente</Text>
          <img src={order.client_signature} alt="Firma del cliente" style={{ width: "100%", borderRadius: 12, background: "#fff" }} />
        </div>
      ) : null}

      <div>
        <Text fw={600} mb={6}>Equipo</Text>
        <Text size="sm" c="dimmed" mb="sm">
          Si hace falta, autorizá o corregí la ONU de esta conexión.
        </Text>
        <SimpleGrid cols={2} spacing="sm">
          {TOOLS.map((tool) => {
            const Icon = tool.icon;
            return (
              <Link key={tool.action} to={`/herramientas/${tool.action}?${toolQuery}`} className="portal-tile" style={{ minHeight: 0, textDecoration: "none", color: "inherit" }}>
                <Icon size={20} />
                <Text fw={600} size="sm">{tool.label}</Text>
              </Link>
            );
          })}
        </SimpleGrid>
      </div>

      <Modal opened={confirmOpen} onClose={() => !closing && setConfirmOpen(false)} title="Conforme" centered fullScreen={false}>
        <Stack>
          <Text size="sm">Que el cliente firme acá. Con eso se cierra la instalación.</Text>
          {confirmOpen ? <SignaturePad onChange={setSignature} /> : null}
          <ActionButton className="inst-close" variant="filled" fullWidth leftSection={<IconCheck size={18} />} loading={closing} disabled={!signature} onClick={() => void closeOrder()}>
            Conforme
          </ActionButton>
          <Button variant="default" disabled={closing} onClick={() => setConfirmOpen(false)}>Cancelar</Button>
        </Stack>
      </Modal>
    </Stack>
  );
}
