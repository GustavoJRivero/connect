import React, { useEffect, useState } from "react";
import { Modal, Select, Grid, Alert, Group, Text, NumberInput, Switch } from "@mantine/core";
import { api } from "../api";
import { Button, Field } from "../ui";
import { IpPoolPicker } from "./IpPoolPicker";
import { AUTHORIZE_TYPE_HUAWEI, OnuSerialFields, onuAuthorizeError, onuAuthorizeFields, snLooksHuawei } from "./OnuSerialFields";
import { formatApiError } from "../format";

export function ConnectionEditModal(props: {
  open: boolean;
  connection: { id: number; server_id?: number; plan_profile?: string; service_address?: string; location?: string; ip?: string; pppoe_username?: string; pppoe_name?: string; pppoe_password?: string; pon_sn?: string; onu_authorize_type?: string | null; billing_day?: number | null; prorate_first_month?: boolean } | null;
  servers: { id: number; name: string; host: string; port: number }[];
  planOptions: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const conn = props.connection;
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [serverId, setServerId] = useState("");
  const [planProfile, setPlanProfile] = useState("50M");
  const [serviceAddress, setServiceAddress] = useState("");
  const [location, setLocation] = useState("");
  const [ip, setIp] = useState("");
  const [ipMode, setIpMode] = useState<"auto" | "manual">("auto");
  const [pppoeUsername, setPppoeUsername] = useState("");
  const [pppoePassword, setPppoePassword] = useState("");
  const [ponSn, setPonSn] = useState("");
  const [onuHuawei, setOnuHuawei] = useState<boolean | null>(null);
  const [onuOtherType, setOnuOtherType] = useState("");
  const [customBillingDay, setCustomBillingDay] = useState(false);
  const [billingDay, setBillingDay] = useState<number>(1);
  const [prorateFirstMonth, setProrateFirstMonth] = useState(true);

  useEffect(() => {
    if (!props.open) return;
    setError(null);
    setServerId(conn?.server_id != null ? String(conn.server_id) : "");
    setPlanProfile(String(conn?.plan_profile ?? "50M"));
    setServiceAddress(String(conn?.service_address ?? ""));
    setLocation(String(conn?.location ?? ""));
    const initialIp = String(conn?.ip ?? "");
    setIp(initialIp);
    setIpMode(initialIp ? "manual" : "auto");
    setPppoeUsername(String(conn?.pppoe_username ?? conn?.pppoe_name ?? ""));
    setPppoePassword(String(conn?.pppoe_password ?? ""));
    const initialSn = String(conn?.pon_sn ?? "");
    const initialType = String(conn?.onu_authorize_type ?? "");
    setPonSn(initialSn);
    if (snLooksHuawei(initialSn) && initialType === AUTHORIZE_TYPE_HUAWEI) {
      setOnuHuawei(true);
      setOnuOtherType("");
    } else if (snLooksHuawei(initialSn) && initialType && initialType !== AUTHORIZE_TYPE_HUAWEI) {
      setOnuHuawei(false);
      setOnuOtherType(initialType);
    } else {
      setOnuHuawei(null);
      setOnuOtherType("");
    }
    const hasOverride = conn?.billing_day != null;
    setCustomBillingDay(hasOverride);
    setBillingDay(hasOverride ? Number(conn?.billing_day) : 1);
    setProrateFirstMonth(conn?.prorate_first_month ?? true);
  }, [props.open, conn?.id, conn?.server_id, conn?.plan_profile, conn?.service_address, conn?.location, conn?.ip, conn?.pppoe_username, conn?.pppoe_name, conn?.pppoe_password, conn?.pon_sn, conn?.onu_authorize_type, conn?.billing_day, conn?.prorate_first_month]);

  async function save() {
    if (saving) return;
    setError(null);
    if (!conn?.id) return;
    if (!planProfile.trim()) {
      setError("Seleccioná un plan.");
      return;
    }
    const onuError = onuAuthorizeError(ponSn, onuHuawei, onuOtherType);
    if (onuError) {
      setError(onuError);
      return;
    }
    setSaving(true);
    try {
      await api.updateConnection(Number(conn.id), {
        server_id: serverId ? Number(serverId) : null,
        plan_profile: planProfile,
        service_address: serviceAddress || null,
        location: location || null,
        // En modo "auto" se manda "" para que el backend autoasigne (o limpie si server sin pool).
        ip: ipMode === "manual" ? (ip || null) : "",
        pppoe_username: pppoeUsername.trim() || null,
        pppoe_password: pppoePassword || null,
        pon_sn: ponSn.trim() || null,
        ...onuAuthorizeFields(ponSn, onuHuawei, onuOtherType),
        billing_day: customBillingDay ? billingDay : null,
        prorate_first_month: prorateFirstMonth,
        sync_mikrotik: true,
      });
      props.onSaved();
    } catch (e: unknown) {
      setError(formatApiError(e));
    } finally {
      setSaving(false);
    }
  }

  const planData = (props.planOptions?.length ? props.planOptions : ["25M", "50M", "100M", "300M"]).map((p) => ({ value: p, label: p }));
  const serverData = props.servers.map((s) => ({ value: String(s.id), label: `#${s.id} — ${s.name} (${s.host}:${s.port})` }));

  return (
    <Modal opened={props.open} onClose={props.onClose} title={`Editar conexión #${conn?.id}`} size="lg">
      {error ? (
        <Alert color="red" className="sc-error" title="Error" mb="md">
          {error}
        </Alert>
      ) : null}
      <Grid>
        <Grid.Col span={{ base: 12, md: 6 }}>
          <Select label="Servidor PPPoE (Mikrotik)" value={serverId} onChange={(v) => v != null && setServerId(v)} data={[{ value: "", label: "(Seleccionar servidor)" }, ...serverData]} />
          <Text size="xs" c="dimmed" mt="xs">No se edita el estado desde acá.</Text>
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 6 }}>
          <Select label="Plan" value={planProfile} onChange={(v) => v && setPlanProfile(v)} data={planData} />
        </Grid.Col>
      </Grid>
      <Field label="Domicilio del servicio" value={serviceAddress} onChange={setServiceAddress} maxLength={255} />
      <Field label="Ubicación (referencia / GPS / barrio)" value={location} onChange={setLocation} maxLength={255} />
      <IpPoolPicker
        serverId={serverId ? Number(serverId) : null}
        ip={ip}
        onChange={setIp}
        mode={ipMode}
        onModeChange={setIpMode}
        excludeIp={String(conn?.ip ?? "") || undefined}
      />
      <Grid>
        <Grid.Col span={6}><Field label="Usuario PPPoE" value={pppoeUsername} onChange={setPppoeUsername} autoComplete="off" /></Grid.Col>
        <Grid.Col span={6}><Field label="Contraseña PPPoE" value={pppoePassword} onChange={setPppoePassword} type="password" autoComplete="new-password" /></Grid.Col>
      </Grid>
      <OnuSerialFields
        sn={ponSn}
        onSnChange={setPonSn}
        huawei={onuHuawei}
        onHuaweiChange={setOnuHuawei}
        otherType={onuOtherType}
        onOtherTypeChange={setOnuOtherType}
        label="PON SN (opcional)"
      />
      <Text size="sm" fw={500} mt="md" mb={4}>Facturación</Text>
      <Switch
        label="Día de facturación propio"
        checked={customBillingDay}
        onChange={(e) => setCustomBillingDay(e.currentTarget.checked)}
        mb="sm"
      />
      {customBillingDay ? (
        <NumberInput
          label="Día de facturación"
          value={billingDay}
          onChange={(v) => setBillingDay(Number(v) || 1)}
          min={1}
          max={28}
          mb="sm"
          maw={160}
        />
      ) : null}
      <Switch
        label="Prorratear primer mes"
        checked={prorateFirstMonth}
        onChange={(e) => setProrateFirstMonth(e.currentTarget.checked)}
      />
      <Group justify="flex-end" mt="md">
        <Button variant="default" disabled={saving} onClick={props.onClose}>Cancelar</Button>
        <Button variant="primary" loading={saving} onClick={save}>Guardar</Button>
      </Group>
    </Modal>
  );
}
