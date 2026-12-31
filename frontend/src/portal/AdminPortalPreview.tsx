import React, { useEffect, useState } from "react";
import { Alert, Anchor, Center, Loader, Stack } from "@mantine/core";
import { api, type ClientPortalPreview } from "../api";
import { formatApiError } from "../format";
import { PortalShell } from "./PortalShell";

export function AdminPortalPreview({ clientId }: { clientId: number }) {
  const [data, setData] = useState<ClientPortalPreview | null>(null);
  const [error, setError] = useState("");
  const back = `/4dmin/clients/${clientId}`;

  useEffect(() => {
    let active = true;
    const onStorage = (event: StorageEvent) => {
      if (event.key === "sc_token" || event.key === null) {
        active = false;
        setData(null);
        setError("Cambió la sesión de administración. Volvé a abrir la ficha.");
      }
    };
    window.addEventListener("storage", onStorage);
    api.previewClientPortal(clientId)
      .then(result => { if (active) setData(result); })
      .catch(e => { if (active) setError(formatApiError(e)); });
    return () => {
      active = false;
      window.removeEventListener("storage", onStorage);
    };
  }, [clientId]);

  if (error) {
    return (
      <Stack maw={580} mx="auto" p="lg">
        <Alert color="red" title="No se pudo abrir el portal">{error}</Alert>
        <Anchor href={back}>Volver a la ficha</Anchor>
      </Stack>
    );
  }
  if (!data) return <Center mih="50vh"><Loader /></Center>;
  return (
    <PortalShell
      name={data.profile.full_name}
      kind={data.profile.kind}
      unread={data.summary.unread_notifications}
      preview={data}
      onLogout={() => window.location.replace(back)}
      onRefresh={() => window.location.reload()}
    />
  );
}
