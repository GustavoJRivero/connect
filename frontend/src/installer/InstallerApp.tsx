import React, { useEffect, useState } from "react";
import { NavLink, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { Center, Loader, Paper, Stack, Text, Title } from "@mantine/core";
import { IconListCheck, IconTool } from "@tabler/icons-react";
import Login from "../Login";
import { setToken } from "../api";
import { formatApiError } from "../format";
import { Button } from "../ui";
import { installerApi } from "./api";
import { OrdersPage } from "./pages/OrdersPage";
import { OrderPage } from "./pages/OrderPage";
import { ToolsPage } from "./pages/ToolsPage";
import { ToolPage } from "./pages/ToolPage";
import "../portal/portal.css";
import "./installer.css";

type Phase = "login" | "checking" | "ready" | "denied" | "error";

function Shell(props: { name: string; onLogout: () => void }) {
  const loc = useLocation();
  const onOrders = loc.pathname === "/" || loc.pathname.startsWith("/ordenes");
  const onTools = loc.pathname.startsWith("/herramientas");
  return (
    <div className="portal-app">
      <header className="portal-top">
        <div className="portal-top-inner">
          <div>
            <div className="portal-brand">Instalador</div>
            <Text size="xs" c="dimmed">{props.name}</Text>
          </div>
          <Button variant="ghost" onClick={props.onLogout}>Salir</Button>
        </div>
      </header>
      <main className="portal-wrap">
        <Outlet />
      </main>
      <nav className="portal-bottom installer-bottom">
        <div className="portal-bottom-inner">
          <NavLink to="/" className={`portal-tab${onOrders ? " active" : ""}`}>
            <IconListCheck size={20} stroke={1.8} />
            Órdenes
          </NavLink>
          <NavLink to="/herramientas" className={`portal-tab${onTools ? " active" : ""}`}>
            <IconTool size={20} stroke={1.8} />
            Herramientas
          </NavLink>
        </div>
      </nav>
    </div>
  );
}

export function InstallerApp() {
  const [phase, setPhase] = useState<Phase>(() => (localStorage.getItem("sc_token") ? "checking" : "login"));
  const [name, setName] = useState("Instalador");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (phase !== "checking") return;
    let alive = true;
    installerApi
      .me()
      .then((me) => {
        if (!alive) return;
        setName(me.full_name || me.username);
        setPhase("ready");
      })
      .catch((e: { status?: number }) => {
        if (!alive) return;
        if (e?.status === 403) setPhase("denied");
        else if (e?.status === 401) setPhase("login");
        else {
          setError(formatApiError(e));
          setPhase("error");
        }
      });
    return () => {
      alive = false;
    };
  }, [phase]);

  useEffect(() => {
    const onUnauthorized = () => setPhase("login");
    window.addEventListener("sc:unauthorized", onUnauthorized);
    return () => window.removeEventListener("sc:unauthorized", onUnauthorized);
  }, []);

  async function logout() {
    try {
      await installerApi.logout();
    } catch {
      // la sesión se cierra igual
    }
    setToken(null);
    setPhase("login");
  }

  if (phase === "login") {
    return <Login onLoggedIn={() => setPhase("checking")} />;
  }

  if (phase === "checking") {
    return (
      <Center mih="100vh">
        <Loader color="violet" />
      </Center>
    );
  }

  if (phase === "denied") {
    return (
      <div className="portal-app">
        <main className="portal-wrap">
          <Paper withBorder radius="lg" p="lg">
            <Stack gap="sm">
              <Title order={3}>Esta cuenta no es de instalador</Title>
              <Text size="sm" c="dimmed">
                El portal es para usuarios con rol de técnico. Si trabajás en la oficina, entrá al panel.
              </Text>
              <Button variant="primary" onClick={() => { window.location.href = "/4dmin"; }}>Ir al panel</Button>
              <Button variant="default" onClick={() => void logout()}>Salir</Button>
            </Stack>
          </Paper>
        </main>
      </div>
    );
  }

  if (phase === "error") {
    return (
      <div className="portal-app">
        <main className="portal-wrap">
          <Paper withBorder radius="lg" p="lg">
            <Stack gap="sm">
              <Title order={3}>No pudimos abrir el portal</Title>
              <Text size="sm">{error}</Text>
              <Button variant="primary" onClick={() => setPhase("checking")}>Reintentar</Button>
            </Stack>
          </Paper>
        </main>
      </div>
    );
  }

  return (
    <Routes>
      <Route element={<Shell name={name} onLogout={() => void logout()} />}>
        <Route index element={<OrdersPage />} />
        <Route path="ordenes/:id" element={<OrderPage />} />
        <Route path="herramientas" element={<ToolsPage />} />
        <Route path="herramientas/:action" element={<ToolPage />} />
        <Route path="*" element={<OrdersPage />} />
      </Route>
    </Routes>
  );
}
