import React from "react";
import { Group, Text, TextInput } from "@mantine/core";
import { Button } from "../ui";

export const AUTHORIZE_TYPE_DEFAULT = "GENERIC-GPON";
export const AUTHORIZE_TYPE_HUAWEI = "GENERIC-XGPON";

export function snLooksHuawei(raw: string): boolean {
  let sn = raw.replace(/[^0-9A-Za-z]/g, "").toUpperCase();
  if (/^[0-9A-F]{16}$/.test(sn)) {
    try {
      const vendor = String.fromCharCode(
        parseInt(sn.slice(0, 2), 16),
        parseInt(sn.slice(2, 4), 16),
        parseInt(sn.slice(4, 6), 16),
        parseInt(sn.slice(6, 8), 16),
      );
      if (/^[A-Z]{4}$/.test(vendor)) sn = vendor + sn.slice(8);
    } catch {
      // el serial queda como vino
    }
  }
  return sn.startsWith("HWTC");
}

export function onuAuthorizeFields(sn: string, huawei: boolean | null, otherType: string): { onu_is_huawei: boolean | null; onu_other_type: string | null } {
  if (!snLooksHuawei(sn)) return { onu_is_huawei: null, onu_other_type: null };
  return {
    onu_is_huawei: huawei,
    onu_other_type: huawei === false ? otherType.trim() || null : null,
  };
}

export function onuAuthorizeError(sn: string, huawei: boolean | null, otherType: string): string | null {
  if (!sn.trim() || !snLooksHuawei(sn)) return null;
  if (huawei == null) return "El serial parece Huawei. Confirmá si es una ONU Huawei.";
  if (huawei === false && !otherType.trim()) return "Si no es Huawei, escribí qué ONU es.";
  return null;
}

export function OnuSerialFields(props: {
  sn: string;
  onSnChange: (value: string) => void;
  huawei: boolean | null;
  onHuaweiChange: (value: boolean | null) => void;
  otherType: string;
  onOtherTypeChange: (value: string) => void;
  label?: string;
}) {
  const huaweiSn = snLooksHuawei(props.sn);
  const typeLabel = props.huawei
    ? AUTHORIZE_TYPE_HUAWEI
    : props.huawei === false
      ? props.otherType.trim()
      : huaweiSn
        ? ""
        : props.sn.trim()
          ? AUTHORIZE_TYPE_DEFAULT
          : "";

  return (
    <div>
      <TextInput
        label={props.label ?? "PON SN de la ONU"}
        placeholder="ej: HWTC1234ABCD"
        value={props.sn}
        onChange={(e) => {
          const next = e.currentTarget.value;
          props.onSnChange(next);
          if (!snLooksHuawei(next)) props.onHuaweiChange(null);
        }}
        maxLength={64}
      />
      {huaweiSn ? (
        <div style={{ marginTop: 8 }}>
          <Text size="sm" mb={6}>¿Es una ONU Huawei?</Text>
          <Group gap="xs">
            <Button variant={props.huawei === true ? "primary" : "default"} onClick={() => props.onHuaweiChange(true)}>Sí</Button>
            <Button variant={props.huawei === false ? "primary" : "default"} onClick={() => props.onHuaweiChange(false)}>No</Button>
          </Group>
          {props.huawei === false ? (
            <TextInput
              mt="xs"
              label="¿Cuál es?"
              placeholder="Marca o tipo"
              value={props.otherType}
              onChange={(e) => props.onOtherTypeChange(e.currentTarget.value)}
              maxLength={120}
            />
          ) : null}
        </div>
      ) : null}
      {typeLabel ? <Text size="xs" c="dimmed" mt={6}>Al autorizar se usa {typeLabel}.</Text> : null}
    </div>
  );
}
