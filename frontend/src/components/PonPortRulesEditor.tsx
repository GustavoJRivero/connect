import React, { useEffect, useState } from "react";
import { ActionIcon, Group, NumberInput, Select, Stack, Text } from "@mantine/core";
import { IconTrash } from "@tabler/icons-react";
import { api } from "../api";
import { formatApiError } from "../format";
import { notifyError, notifySuccess } from "../notify";
import { Button } from "../ui";

type Rule = { id: number; server_id: number; server_name?: string | null; board: number; port: number; cvlan: number };
type Server = { id: number; name: string };

export function PonPortRulesEditor() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [servers, setServers] = useState<Server[]>([]);
  const [serverId, setServerId] = useState<string | null>(null);
  const [board, setBoard] = useState<number | string>("");
  const [port, setPort] = useState<number | string>("");
  const [cvlan, setCvlan] = useState<number | string>("");
  const [busy, setBusy] = useState(false);

  async function reload() {
    const [nextRules, nextServers] = await Promise.all([
      api.listPonPortRules() as Promise<Rule[]>,
      api.listServers() as Promise<Server[]>,
    ]);
    setRules(nextRules);
    setServers(nextServers);
  }

  useEffect(() => {
    reload().catch((e) => notifyError(formatApiError(e)));
  }, []);

  async function add() {
    setBusy(true);
    try {
      await api.createPonPortRule({
        server_id: Number(serverId),
        board: Number(board),
        port: Number(port),
        cvlan: Number(cvlan),
      });
      setBoard("");
      setPort("");
      setCvlan("");
      await reload();
      notifySuccess("Regla guardada.");
    } catch (e) {
      notifyError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: number) {
    try {
      await api.deletePonPortRule(id);
      setRules((rows) => rows.filter((row) => row.id !== id));
    } catch (e) {
      notifyError(formatApiError(e));
    }
  }

  const ready = serverId && board !== "" && port !== "" && cvlan !== "";

  return (
    <Stack gap="sm">
      <div>
        <Text size="sm" fw={600}>Tarjeta, puerto y CVLAN</Text>
        <Text size="xs" c="dimmed">
          El instalador usa esta tabla al consultar y al autorizar. Cada tarjeta y puerto apunta a un servidor PPPoE.
        </Text>
      </div>
      {rules.length === 0 ? <Text size="sm" c="dimmed">Todavía no hay reglas.</Text> : null}
      {rules.map((rule) => (
        <Group key={rule.id} justify="space-between" wrap="nowrap">
          <Text size="sm">
            Tarjeta {rule.board} · puerto {rule.port} · CVLAN {rule.cvlan}
            <Text span c="dimmed"> · {rule.server_name || "Servidor"}</Text>
          </Text>
          <ActionIcon variant="subtle" color="red" aria-label="Quitar regla" onClick={() => void remove(rule.id)}>
            <IconTrash size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Select
        label="Servidor PPPoE"
        placeholder="Elegí un servidor"
        data={servers.map((server) => ({ value: String(server.id), label: server.name }))}
        value={serverId}
        onChange={setServerId}
        searchable
      />
      <Group grow align="flex-end">
        <NumberInput label="Tarjeta" min={0} max={64} value={board} onChange={setBoard} />
        <NumberInput label="Puerto" min={0} max={64} value={port} onChange={setPort} />
        <NumberInput label="CVLAN" min={1} max={4094} value={cvlan} onChange={setCvlan} />
      </Group>
      <Button variant="default" disabled={!ready} loading={busy} onClick={() => void add()}>Agregar regla</Button>
    </Stack>
  );
}
