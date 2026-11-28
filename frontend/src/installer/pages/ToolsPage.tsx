import React from "react";
import { Link } from "react-router-dom";
import { SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconAntennaBars5, IconPlugConnected, IconRefresh, IconTrash, IconReplace } from "@tabler/icons-react";

const TOOLS = [
  { action: "consultar", title: "Consultar ONU", text: "Tarjeta, puerto y servidor según el serial." },
  { action: "autorizar", title: "Autorizar ONU", text: "La autoriza si está sin configurar y aplica la CVLAN del puerto." },
  { action: "vlan", title: "Cambiar VLAN", text: "Pone la VLAN configurada y resincroniza." },
  { action: "tipo", title: "Cambiar tipo", text: "Para ONU Huawei que tienen que quedar en el tipo genérico." },
  { action: "eliminar", title: "Eliminar ONU", text: "La da de baja con motivo: Baja, Cambio o Traslado." },
];

const ICONS: Record<string, React.ComponentType<{ size?: number | string }>> = {
  consultar: IconAntennaBars5,
  autorizar: IconPlugConnected,
  vlan: IconRefresh,
  tipo: IconReplace,
  eliminar: IconTrash,
};

export function ToolsPage() {
  return (
    <Stack gap="md">
      <div>
        <Title order={2}>Herramientas</Title>
        <Text size="sm" c="dimmed">Para corregir una ONU en el momento, con o sin orden.</Text>
      </div>
      <SimpleGrid cols={1} spacing="sm">
        {TOOLS.map((tool) => {
          const Icon = ICONS[tool.action];
          return (
            <Link key={tool.action} to={`/herramientas/${tool.action}`} className="portal-tile" style={{ minHeight: 0, textDecoration: "none", color: "inherit" }}>
              <Icon size={22} />
              <Text fw={600}>{tool.title}</Text>
              <Text size="sm" c="dimmed">{tool.text}</Text>
            </Link>
          );
        })}
      </SimpleGrid>
    </Stack>
  );
}
