import React from "react";
import { OnuManagePanel, type OnuManageApi } from "../components/OnuManagePanel";
import { portalApi } from "./api";

const portalOnuApi: OnuManageApi = {
  onu: (id) => portalApi.onu(id),
  onuWifi: (id) => portalApi.onuWifi(id),
  setOnuWifi: (id, payload) => portalApi.setOnuWifi(id, payload),
  rebootOnu: (id) => portalApi.rebootOnu(id),
  onuHosts: (id) => portalApi.onuHosts(id),
};

export function RouterPanel(props: { connectionId: number }) {
  return (
    <OnuManagePanel
      connectionId={props.connectionId}
      api={portalOnuApi}
      title="Tu equipo"
      wifiTitle="Tu WiFi"
      unavailableFallback="La administración de tu equipo no está disponible para esta conexión."
      rebootConfirmText="Tu internet se va a cortar mientras el equipo se reinicia. Suele tardar entre 2 y 5 minutos en volver."
      onlineAgainText="Tu equipo volvió a estar en línea."
    />
  );
}
