import React, { useState } from "react";
import {
  Alert, FileInput, Group, Pagination, Paper, Select, Stack, Table, Text, TextInput,
} from "@mantine/core";
import { IconFileUpload } from "@tabler/icons-react";
import { api, type OnuSerialPreview } from "../api";
import { formatApiError } from "../format";
import { Button } from "../ui";
import { ConfirmDialog, type ConfirmState } from "./ConfirmDialog";

const PAGE_SIZE = 10;

export function OnuSerialImport() {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<OnuSerialPreview | null>(null);
  const [updated, setUpdated] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const rows = preview?.rows ?? [];
  const ready = rows.filter(r => r.status === "ready").length;
  const same = rows.filter(r => r.status === "same").length;
  const review = rows.length - ready - same;
  const term = search.trim().toLowerCase();
  const filtered = rows.filter(r =>
    (filter === "all" || r.status === filter) &&
    (!term || [r.name, r.username, r.sn, r.current_sn, r.client, r.reason].some(v => v?.toLowerCase().includes(term)))
  );

  async function analyze() {
    if (!file) return;
    setBusy(true);
    setPreview(null);
    setUpdated(null);
    setError("");
    setPage(1);
    setSearch("");
    setFilter("all");
    try {
      setPreview(await api.previewOnuSerials(file));
    } catch (e) {
      setError(formatApiError(e));
    } finally {
      setBusy(false);
    }
  }

  function confirmImport() {
    if (!file || !preview || !ready) return;
    setConfirm({
      title: "¿Cargar los seriales de ONU?",
      message: `Se completarán ${ready} conexiones sin SN de todo el archivo, incluso las que no se ven con el filtro actual. No se reemplazará ningún serial.`,
      confirmLabel: `Cargar ${ready} SN`,
      onConfirm: async () => {
        setBusy(true);
        setError("");
        try {
          const result = await api.applyOnuSerials(file, preview.preview_id);
          setUpdated(result.updated);
        } catch (e) {
          setPreview(null);
          setError(formatApiError(e));
        } finally {
          setBusy(false);
        }
      },
    });
  }

  return (
    <Paper withBorder p="md" radius="md">
      <ConfirmDialog state={confirm} onClose={() => setConfirm(null)} />
      <Stack gap="sm">
        <div>
          <Text fw={600}>Importar seriales de ONU (PON SN)</Text>
          <Text size="sm" c="dimmed">
            Se cruza el usuario PPPoE exacto, incluidos los ceros iniciales. El nombre es solo de referencia.
            Se completan únicamente SN vacíos en Connect, sin modificar MikroTik ni SmartOLT.
          </Text>
        </div>
        <Group align="end">
          <FileInput
            label="CSV con columnas nombre, ponsn y userpppoe"
            placeholder="Seleccionar archivo .csv"
            accept=".csv"
            clearable
            leftSection={<IconFileUpload size={17} />}
            style={{ flex: "1 1 260px" }}
            value={file}
            disabled={busy}
            onChange={next => {
              setFile(next);
              setPreview(null);
              setUpdated(null);
              setError("");
            }}
          />
          <Button variant="primaryLight" disabled={!file || busy} loading={busy && !preview} onClick={analyze}>
            Analizar CSV
          </Button>
        </Group>
        {error && <Alert color="red">{error}</Alert>}
        {preview && (
          <>
            <Alert color={updated !== null ? "green" : "blue"} title={updated !== null
              ? `Se cargaron ${updated} seriales`
              : `${rows.length} filas analizadas · Sin cambios guardados`}>
              {updated === null && `${ready} para cargar · `}{same} ya coincidían · {review} para revisar.
              {review > 0 && " Las filas para revisar se omiten."}
            </Alert>
            <Group>
              <Select
                aria-label="Filtrar por resultado"
                allowDeselect={false}
                value={filter}
                onChange={value => { setFilter(value ?? "all"); setPage(1); }}
                data={[
                  { value: "all", label: `Todas (${rows.length})` },
                  { value: "ready", label: `${updated === null ? "Para cargar" : "Cargadas"} (${ready})` },
                  { value: "same", label: `Ya coincidían (${same})` },
                  { value: "review", label: `Para revisar (${review})` },
                ]}
              />
              <TextInput
                placeholder="Buscar PPPoE, SN, nombre o motivo"
                aria-label="Buscar en el CSV"
                style={{ flex: "1 1 220px" }}
                value={search}
                onChange={e => { setSearch(e.currentTarget.value); setPage(1); }}
              />
            </Group>
            <Table.ScrollContainer minWidth={660}>
              <Table fz="xs" striped style={{ overflowWrap: "anywhere" }}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Fila</Table.Th>
                    <Table.Th>PPPoE</Table.Th>
                    <Table.Th>Nombre CSV</Table.Th>
                    <Table.Th>Cliente en Connect</Table.Th>
                    <Table.Th>SN del CSV</Table.Th>
                    <Table.Th>Resultado</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map(r => (
                    <Table.Tr key={r.line}>
                      <Table.Td>{r.line}</Table.Td>
                      <Table.Td>{r.username || "—"}</Table.Td>
                      <Table.Td>{r.name || "—"}</Table.Td>
                      <Table.Td>
                        {r.client ?? "—"}
                        {r.connection_id && <Text size="xs" c="dimmed">Conexión #{r.connection_id}</Text>}
                      </Table.Td>
                      <Table.Td>{r.sn || "—"}</Table.Td>
                      <Table.Td>
                        <Text size="xs" c={r.status === "review" ? "orange" : r.status === "ready" ? "teal" : "dimmed"}>
                          {updated !== null && r.status === "ready" ? "Cargado" : r.reason}
                        </Text>
                        {r.current_sn && r.status === "review" && <Text size="xs">Actual: {r.current_sn}</Text>}
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {!filtered.length && <Text size="sm" c="dimmed">No hay filas con ese filtro.</Text>}
            <Group justify="space-between">
              <Pagination size="sm" value={page} onChange={setPage} total={Math.ceil(filtered.length / PAGE_SIZE)} hideWithOnePage />
              {updated === null && ready > 0 && (
                <Button variant="primary" loading={busy} onClick={confirmImport}>Cargar {ready} SN faltantes</Button>
              )}
            </Group>
          </>
        )}
      </Stack>
    </Paper>
  );
}
