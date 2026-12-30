export type Workspace = { id: string; name: string; createdAt: string };
export type Mode = "local" | "gemini";
export type Role = "Admin" | "Editor" | "Reader";
export type Profile = {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  workspace_ids: string[];
};
export type User = Profile & { is_active: boolean; created_at: string };
export type LoginResult = { access_token: string; profile: Profile };
export type DocumentItem = {
  id: string;
  workspaceId: string;
  title: string;
  filename: string;
  sizeBytes: number;
  chunkCount: number;
  status: "indexing" | "ready" | "deleting";
  createdAt: string;
  ocrWarning: string | null;
  ocrPages: number[];
};
export type Citation = {
  index: number;
  documentId: string;
  documentTitle: string;
  pageOrSection: string;
  pageNumber: number | null;
  sectionTitle: string | null;
  excerpt: string;
  score: number;
};
export type Answer = {
  answer: string;
  grounded: boolean;
  mode: Mode;
  confidence: number;
  citations: Citation[];
} & ({ kind: "query"; queryId: string } | { kind: "catalog"; queryId: null });
export type Analytics = {
  total_documents: number;
  total_queries: number;
  grounded_rate: number;
  total_gaps: number;
  most_cited_documents: { documentId: string; documentTitle: string; count: number }[];
  knowledge_gaps: { queryId: string; question: string; workspaceName: string; createdAt: string }[];
};

const apiBase = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");
const sessionKey = "documind.session";
export const sessionExpired = "documind:session-expired";
export const workspaceAccessChanged = "documind:workspace-access-changed";
let token: string | null | undefined;

export function sessionToken() {
  if (token === undefined && typeof window !== "undefined") {
    try { token = window.sessionStorage.getItem(sessionKey); } catch { token = null; }
  }
  return token ?? null;
}

export function saveSession(value: string | null) {
  token = value;
  try {
    if (value) window.sessionStorage.setItem(sessionKey, value);
    else window.sessionStorage.removeItem(sessionKey);
  } catch {
    // The in-memory session works when browser storage is disabled.
  }
}

export class ApiError extends Error {
  constructor(message: string, public readonly status: number) { super(message); }
}

async function fetchResponse(path: string, init?: RequestInit): Promise<Response> {
  const activeToken = path === "/api/auth/login" ? null : sessionToken();
  const headers = new Headers(init?.headers);
  if (activeToken) headers.set("Authorization", `Bearer ${activeToken}`);
  let response: Response;
  try {
    response = await fetch(`${apiBase}${path}`, { cache: "no-store", ...init, headers });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error("No se pudo conectar con DocuMind. Intenta de nuevo.");
  }
  if (!response.ok) {
    if (activeToken && activeToken === sessionToken()) {
      if (response.status === 401) {
        saveSession(null);
        window.dispatchEvent(new Event(sessionExpired));
      } else if (response.status === 403) {
        window.dispatchEvent(new Event(workspaceAccessChanged));
      }
    }
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    throw new ApiError(
      typeof body.detail === "string" ? body.detail : "No se pudo completar la solicitud. Intenta de nuevo.",
      response.status,
    );
  }
  return response;
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetchResponse(path, init);
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export function postJson<T>(path: string, data: object, signal?: AbortSignal, method = "POST") {
  return request<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal,
  });
}

export async function downloadFile(id: string, fallback: string) {
  const response = await fetchResponse(`/api/documents/${encodeURIComponent(id)}/file`);
  const disposition = response.headers.get("Content-Disposition");
  const encoded = disposition?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const ascii = disposition?.match(/filename="([^"]+)"/i)?.[1];
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = encoded ? decodeURIComponent(encoded) : (ascii ?? fallback);
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const shortDate = new Intl.DateTimeFormat("es-MX", {
  day: "2-digit", month: "short", year: "numeric",
});
export const percent = new Intl.NumberFormat("es-MX", {
  style: "percent", maximumFractionDigits: 1,
});
export const number = new Intl.NumberFormat("es-MX");

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Ocurrió un error. Intenta de nuevo.";
}
