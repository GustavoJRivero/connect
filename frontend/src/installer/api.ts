import { API_BASE_URL, setToken, type ApiError } from "../api";

function authHeaders(): Headers {
  const headers = new Headers();
  const token = localStorage.getItem("sc_token");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return headers;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = authHeaders();
  headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch (e: unknown) {
    const err: ApiError = {
      status: 0,
      body: { error: "network_error", message: e instanceof Error ? e.message : "Sin conexión" },
    };
    throw err;
  }
  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = { message: text.slice(0, 300) };
    }
  }
  if (!res.ok) {
    if (res.status === 401) {
      setToken(null);
      window.dispatchEvent(new CustomEvent("sc:unauthorized", { detail: { path } }));
    }
    const err: ApiError = { status: res.status, body };
    throw err;
  }
  return body as T;
}

export type InstallerMe = { id: number; username: string; full_name: string; is_technician: boolean };

export type InstallerConfig = {
  vlan: string;
  upload_profile: string;
  download_profile: string;
  authorize_onu_type: string;
  change_onu_type: string;
  zone: string;
  onu_mode: string;
  smartolt_configured: boolean;
  writes_enabled: boolean;
};

export type InstallerOrder = {
  id: number;
  created_at?: string;
  status: string;
  client_name?: string | null;
  client_phone?: string | null;
  service_address?: string | null;
  plan_profile?: string | null;
  pon_sn?: string | null;
  connection_id?: number | null;
  server_name?: string | null;
  location_url?: string | null;
  latitude?: string | null;
  longitude?: string | null;
  nap_name?: string | null;
  fiber_meters?: string | null;
  expires_at?: string | null;
  confirmed_at?: string | null;
  notes?: string | null;
  technician?: string | null;
  signed?: boolean;
  client_signature?: string | null;
};

export type OnuConsult = {
  sn: string;
  board: number;
  port: number;
  olt?: string | null;
  onu?: string | null;
  cvlan?: number | null;
  server_name: string;
  copy_text: string;
};

export const installerApi = {
  me(): Promise<InstallerMe> {
    return request("/api/installer/me");
  },
  config(): Promise<InstallerConfig> {
    return request("/api/installer/config");
  },
  orders(status: "RESERVADO" | "INSTALADA"): Promise<{ items: InstallerOrder[] }> {
    return request(`/api/installer/orders?status=${status}`);
  },
  order(id: number): Promise<InstallerOrder> {
    return request(`/api/installer/orders/${id}`);
  },
  close(id: number, signature: string): Promise<InstallerOrder> {
    return request(`/api/installer/orders/${id}/close`, { method: "POST", body: JSON.stringify({ signature }) });
  },
  async pdf(id: number): Promise<Blob> {
    const res = await fetch(`${API_BASE_URL}/api/installer/orders/${id}/pdf`, { headers: authHeaders() });
    if (!res.ok) {
      if (res.status === 401) {
        setToken(null);
        window.dispatchEvent(new CustomEvent("sc:unauthorized"));
      }
      const text = await res.text();
      let body: unknown = null;
      try {
        body = text ? JSON.parse(text) : null;
      } catch {
        body = { message: text };
      }
      const err: ApiError = { status: res.status, body };
      throw err;
    }
    return res.blob();
  },
  consult(sn: string, orderId?: number): Promise<OnuConsult> {
    return request("/api/installer/onu/consult", { method: "POST", body: JSON.stringify({ sn, order_id: orderId }) });
  },
  authorize(sn: string, orderId?: number): Promise<{ sn: string; server_name: string; cvlan: number; vlan: number }> {
    return request("/api/installer/onu/authorize", { method: "POST", body: JSON.stringify({ sn, order_id: orderId }) });
  },
  vlan(sn: string, orderId?: number): Promise<{ sn: string; vlan: number }> {
    return request("/api/installer/onu/vlan", { method: "POST", body: JSON.stringify({ sn, order_id: orderId }) });
  },
  changeType(sn: string, orderId?: number): Promise<{ sn: string; onu_type: string }> {
    return request("/api/installer/onu/type", { method: "POST", body: JSON.stringify({ sn, order_id: orderId }) });
  },
  remove(sn: string, reason: string, orderId?: number): Promise<{ sn: string; reason: string }> {
    return request("/api/installer/onu/delete", {
      method: "POST",
      body: JSON.stringify({ sn, reason, order_id: orderId }),
    });
  },
  logout() {
    return request("/api/auth/logout", { method: "POST", body: "{}" });
  },
};
