import React, { useEffect } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ActionIcon, Badge, Group, Text, UnstyledButton, Box } from "@mantine/core";
import {
  IconBell,
  IconFileInvoice,
  IconHeadset,
  IconHome,
  IconLogout,
  IconWifi,
} from "@tabler/icons-react";
import { BrandLogo } from "../BrandLogo";
import type { ClientPortalPreview } from "../api";
import { PortalErrorBoundary } from "./ErrorBoundary";
import "./portal.css";

export type PortalOutletContext = { onRefresh: () => void; preview?: ClientPortalPreview };

const NAV = [
  { to: "/", end: true, label: "Inicio", icon: IconHome },
  { to: "/invoices", label: "Facturas", icon: IconFileInvoice },
  { to: "/connection", label: "Internet", icon: IconWifi },
  { to: "/complaints", label: "Ayuda", icon: IconHeadset },
  { to: "/notices", label: "Avisos", icon: IconBell },
];

// Los nombres vienen como "Apellido Nombre [Segundo nombre]"; las empresas, con la razón social.
function greetingName(fullName: string, kind?: string): string {
  const words = fullName.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "vos";
  if (kind === "COMPANY") return fullName.trim();
  const word = words.length >= 2 ? words[1] : words[0];
  return word === word.toUpperCase() ? word.charAt(0) + word.slice(1).toLowerCase() : word;
}

export function PortalShell(props: {
  onLogout: () => void;
  name: string;
  kind?: string;
  unread: number;
  preview?: ClientPortalPreview;
  onRefresh: () => void;
}) {
  const loc = useLocation();
  const navigate = useNavigate();
  const first = greetingName(props.name, props.kind);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [loc.pathname]);

  return (
    <div className="portal-app">
      <header className="portal-top">
        <div className="portal-top-inner">
          <BrandLogo mark={28} wordmarkSize={18} />
          <Group gap={8}>
            <Box pos="relative">
              <ActionIcon variant="subtle" color="violet" size="lg" onClick={() => navigate("/notices")} aria-label="Avisos">
                <IconBell size={20} />
              </ActionIcon>
              {props.unread > 0 ? (
                <Badge size="xs" color="violet" circle style={{ position: "absolute", top: 0, right: 0 }}>
                  {props.unread > 9 ? "9+" : props.unread}
                </Badge>
              ) : null}
            </Box>
            <UnstyledButton onClick={props.onLogout}>
              <Group gap={6}>
                <IconLogout size={16} />
                <Text size="sm">{props.preview ? "Volver a la ficha" : "Salir"}</Text>
              </Group>
            </UnstyledButton>
          </Group>
        </div>
        {props.preview && (
          <Box bg="var(--mantine-color-violet-light)" px="md" py="xs" ta="center">
            <Text size="sm" fw={600} c="violet">Administrador · Solo lectura</Text>
            <Text size="sm" truncate>{props.name} · #{props.preview.profile.id}</Text>
          </Box>
        )}
      </header>

      <main className="portal-wrap">
        {loc.pathname === "/" ? (
          <Text c="dimmed" mb={4} fw={500}>Hola, {first}</Text>
        ) : null}
        <PortalErrorBoundary>
          <Outlet context={{ onRefresh: props.onRefresh, preview: props.preview } satisfies PortalOutletContext} />
        </PortalErrorBoundary>
      </main>

      <nav className="portal-bottom">
        <div className="portal-bottom-inner">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `portal-tab${isActive ? " active" : ""}`}
            >
              <span style={{ position: "relative", display: "inline-flex" }}>
                <item.icon size={20} stroke={1.8} />
                {item.to === "/notices" && props.unread > 0 ? (
                  <Badge size="xs" color="violet" variant="filled" circle style={{ position: "absolute", top: -6, right: -8 }}>
                    {props.unread > 9 ? "9+" : props.unread}
                  </Badge>
                ) : null}
              </span>
              {item.label}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}
