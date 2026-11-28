import React, { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Alert, Anchor, Modal, Select, Stack, Text, TextInput, Title } from "@mantine/core";
import { formatApiError } from "../../format";
import { notifySuccess } from "../../notify";
import { Button } from "../../ui";
import { installerApi, InstallerConfig, OnuConsult } from "../api";

const ACTIONS: Record<string, { title: string; verb: string; danger?: boolean }> = {
  consultar: { title: "Consultar ONU", verb: "Consultar" },
  autorizar: { title: "Autorizar ONU", verb: "Autorizar" },
  vlan: { title: "Cambiar VLAN", verb: "Cambiar VLAN" },
  tipo: { title: "Cambiar tipo de ONU", verb: "Cambiar tipo" },
  eliminar: { title: "Eliminar ONU", verb: "Eliminar", danger: true },
};

const REASONS = [
  { value: "Baja", label: "Baja" },
  { value: "Cambio", label: "Cambio" },
  { value: "Traslado", label: "Traslado" },
];

export function ToolPage() {
  const { action = "" } = useParams();
  const [params] = useSearchParams();
  const meta = ACTIONS[action];
  const orderId = Number(params.get("order") || "") || undefined;
  const [sn, setSn] = useState(params.get("sn") || "");
  const [reason, setReason] = useState<string | null>("Baja");
  const [config, setConfig] = useState<InstallerConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [consult, setConsult] = useState<OnuConsult | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    installerApi.config().then(setConfig).catch(() => setConfig(null));
  }, []);

  if (!meta) {
    return <Anchor component={Link} to="/herramientas">Volver a herramientas</Anchor>;
  }

  const back = orderId ? `/ordenes/${orderId}` : "/herramientas";

  async function run() {
    setBusy(true);
    setError(null);
    setDone(null);
    setConsult(null);
    try {
      if (action === "consultar") {
        const result = await installerApi.consult(sn, orderId);
        setConsult(result);
      } else if (action === "autorizar") {
        const result = await installerApi.authorize(sn, orderId);
        setDone(`ONU autorizada en ${result.server_name}. CVLAN ${result.cvlan}, VLAN ${result.vlan}.`);
        notifySuccess("ONU autorizada.");
      } else if (action === "vlan") {
        const result = await installerApi.vlan(sn, orderId);
        setDone(`La ONU quedó en VLAN ${result.vlan} y se pidió resincronizar.`);
        notifySuccess("VLAN actualizada.");
      } else if (action === "tipo") {
        const result = await installerApi.changeType(sn, orderId);
        setDone(`El tipo quedó en ${result.onu_type}.`);
        notifySuccess("Tipo actualizado.");
      } else if (action === "eliminar") {
        const result = await installerApi.remove(sn, reason || "", orderId);
        setDone(`ONU eliminada. Motivo: ${result.reason}.`);
        notifySuccess("ONU eliminada.");
        setConfirmDelete(false);
      }
    } catch (e) {
      setError(formatApiError(e));
      setConfirmDelete(false);
    } finally {
      setBusy(false);
    }
  }

  function submit() {
    if (action === "eliminar") {
      setConfirmDelete(true);
      return;
    }
    void run();
  }

  async function copy() {
    if (!consult) return;
    try {
      await navigator.clipboard.writeText(consult.copy_text);
      notifySuccess("Datos copiados.");
    } catch {
      setError("No se pudo copiar.");
    }
  }

  return (
    <Stack gap="md">
      <div>
        <Anchor component={Link} to={back} size="sm" c="dimmed">{orderId ? "Volver a la orden" : "Herramientas"}</Anchor>
        <Title order={2} mt={4}>{meta.title}</Title>
      </div>

      {config && !config.smartolt_configured ? (
        <Alert color="yellow" variant="light">SmartOLT no está configurado. Pedile a la oficina que cargue la API.</Alert>
      ) : null}
      {config && action !== "consultar" && !config.writes_enabled ? (
        <Alert color="yellow" variant="light">En este entorno los cambios sobre la ONU están deshabilitados.</Alert>
      ) : null}
      {config && action === "autorizar" ? (
        <Text size="sm" c="dimmed">
          Se autoriza en VLAN {config.vlan}, perfiles {config.upload_profile}/{config.download_profile}, tipo {config.authorize_onu_type}. La CVLAN sale de la tarjeta y el puerto.
        </Text>
      ) : null}
      {config && action === "vlan" ? (
        <Text size="sm" c="dimmed">Pasa la ONU a VLAN {config.vlan} y pide resincronizar la configuración.</Text>
      ) : null}
      {config && action === "tipo" ? (
        <Text size="sm" c="dimmed">Cambia el tipo a {config.change_onu_type}. Usalo en ONU Huawei.</Text>
      ) : null}

      {error ? <Alert color="red" variant="light">{error}</Alert> : null}
      {done ? <Alert color="green" variant="light">{done}</Alert> : null}

      <TextInput
        label="Número de serie"
        value={sn}
        onChange={(e) => setSn(e.currentTarget.value.toUpperCase())}
        placeholder="HWTC00000000"
        autoCapitalize="characters"
        autoCorrect="off"
      />
      {action === "eliminar" ? (
        <Select label="Motivo" data={REASONS} value={reason} onChange={setReason} allowDeselect={false} />
      ) : null}

      <Button variant={meta.danger ? "danger" : "primary"} loading={busy} disabled={!sn.trim() || (action === "eliminar" && !reason)} onClick={submit}>
        {meta.verb}
      </Button>

      {consult ? (
        <div className="portal-tile" style={{ minHeight: 0 }}>
          <dl className="installer-kv">
            <dt>Serial</dt>
            <dd>{consult.sn}</dd>
            <dt>Tarjeta</dt>
            <dd>{consult.board}</dd>
            <dt>Puerto</dt>
            <dd>{consult.port}</dd>
            <dt>Servidor</dt>
            <dd>{consult.server_name}</dd>
            <dt>CVLAN</dt>
            <dd>{consult.cvlan ?? "Sin configurar"}</dd>
            {consult.olt ? (
              <>
                <dt>OLT</dt>
                <dd>{consult.olt}</dd>
              </>
            ) : null}
          </dl>
          <Button variant="default" onClick={() => void copy()}>Copiar</Button>
        </div>
      ) : null}

      <Modal opened={confirmDelete} onClose={() => setConfirmDelete(false)} title="Eliminar ONU" centered>
        <Stack>
          <Text size="sm">
            Se elimina la ONU {sn.trim().toUpperCase()} de SmartOLT. Motivo: {reason}. Esta acción no se deshace.
          </Text>
          <Button variant="danger" loading={busy} onClick={() => void run()}>Eliminar</Button>
          <Button variant="default" onClick={() => setConfirmDelete(false)}>Cancelar</Button>
        </Stack>
      </Modal>
    </Stack>
  );
}
