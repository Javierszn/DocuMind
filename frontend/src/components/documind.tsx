"use client";

import {
  BarChart3, ChevronDown, ChevronRight, Files, Layers3, LogOut, MessageSquareText, Plus, ShieldCheck,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { AccessManagement } from "@/components/access-management";
import { Assistant, type ConversationTurn } from "@/components/assistant";
import { Insights } from "@/components/insights";
import { Library } from "@/components/library";
import { BrandMark, Dialog, ErrorNotice } from "@/components/ui";
import {
  errorMessage, postJson, workspaceAccessChanged, type Mode, type Profile, type Workspace,
} from "@/lib/api";
import { useResource } from "@/lib/use-resource";

const views = [
  { id: "assistant", label: "Asistente", icon: MessageSquareText },
  { id: "library", label: "Biblioteca", icon: Files },
  { id: "analytics", label: "Analítica", icon: BarChart3 },
  { id: "access", label: "Accesos", icon: ShieldCheck },
] as const;
type View = typeof views[number]["id"];
const emptyThread: ConversationTurn[] = [];

export function DocuMind({ profile, onLogout, focusOnEntry }: {
  profile: Profile;
  onLogout: () => void;
  focusOnEntry: boolean;
}) {
  const workspaces = useResource<Workspace[]>("/api/workspaces");
  const health = useResource<{ status: string; mode: Mode }>("/health");
  const [view, setView] = useState<View>("assistant");
  const [selected, setSelected] = useState<string>();
  const [creating, setCreating] = useState(false);
  const [threads, setThreads] = useState<Record<string, ConversationTurn[]>>({});
  const main = useRef<HTMLElement>(null);
  const options = workspaces.data ?? [];
  const workspace = options.find((item) => item.id === selected) ?? options[0];
  const admin = profile.role === "Admin";
  const permittedViews = admin ? views : views.filter((item) => item.id === "assistant" || item.id === "library");
  const currentView = views.find((item) => item.id === view);
  const refreshWorkspaces = workspaces.refresh;

  useEffect(() => {
    if (focusOnEntry) main.current?.focus({ preventScroll: true });
  }, [focusOnEntry]);

  useEffect(() => {
    window.addEventListener(workspaceAccessChanged, refreshWorkspaces);
    return () => window.removeEventListener(workspaceAccessChanged, refreshWorkspaces);
  }, [refreshWorkspaces]);

  return (
    <div className="app-shell">
      <a href="#contenido" className="skip-link">Saltar al contenido</a>
      <aside className="sidebar" aria-label="DocuMind">
        <button className="brand" onClick={() => setView("assistant")} type="button" aria-label="DocuMind, ir al asistente">
          <BrandMark />
          <span><strong>DocuMind</strong><small>Conocimiento interno</small></span>
        </button>
        <nav aria-label="Navegación principal">
          <p className="nav-label">Espacio de trabajo</p>
          {permittedViews.map(({ id, label, icon: Icon }) => (
            <button
              className={`nav-item ${view === id ? "is-active" : ""}`}
              aria-current={view === id ? "page" : undefined}
              key={id}
              type="button"
              onClick={() => setView(id)}
            >
              <Icon size={18} aria-hidden="true" /><span>{label}</span>
              {view === id && <ChevronRight className="nav-chevron" size={14} aria-hidden="true" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span className={`connection-dot ${health.data ? "is-online" : ""}`} />
          <div>
            <strong>{health.data ? (health.data.mode === "gemini" ? "Modo Gemini" : "Modo local") : health.error ? "Sin conexión" : "Conectando"}</strong>
            <small>{health.data?.mode === "gemini" ? "Búsqueda híbrida" : health.data ? "Búsqueda en documentos" : "Servicio de consultas"}</small>
          </div>
        </div>
      </aside>
      <div className="app-main">
        <header className="topbar">
          <div className="breadcrumbs"><span>Conocimiento interno</span><ChevronRight size={13} aria-hidden="true" /><strong>{currentView?.label}</strong></div>
          <div className="workspace-controls">
            <label htmlFor="workspace" className="workspace-label">Espacio activo</label>
            <div className="select-wrap">
              <Layers3 size={16} aria-hidden="true" />
              <select
                id="workspace"
                aria-label="Espacio activo"
                value={workspace?.id ?? ""}
                disabled={options.length === 0}
                onChange={(event) => setSelected(event.target.value)}
              >
                {options.length === 0 && <option value="">{workspaces.loading ? "Cargando espacios…" : "Sin espacios"}</option>}
                {options.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
              <ChevronDown size={14} aria-hidden="true" />
            </div>
            {admin && <button className="icon-button create-workspace" type="button" aria-label="Crear espacio" title="Crear espacio" onClick={() => setCreating(true)}>
              <Plus size={18} aria-hidden="true" />
            </button>}
          </div>
          <div className="session-controls">
            <div className="session-person">
              <strong title={profile.email}>{profile.full_name}</strong>
              <span className="role-label">{profile.role}</span>
            </div>
            <button className="icon-button" type="button" aria-label="Cerrar sesión" title="Cerrar sesión" onClick={onLogout}>
              <LogOut size={17} aria-hidden="true" />
            </button>
          </div>
        </header>
        <main id="contenido" tabIndex={-1} ref={main}>
          {workspaces.error && <div className="workspace-error"><ErrorNotice message={workspaces.error} retry={() => { workspaces.refresh(); health.refresh(); }} /></div>}
          {workspace && <div hidden={view !== "assistant"}>
            <Assistant
              key={workspace.id}
              workspace={workspace}
              turns={threads[workspace.id] ?? emptyThread}
              visible={view === "assistant"}
              updateTurns={(update) => setThreads((current) => ({
                ...current,
                [workspace.id]: update(current[workspace.id] ?? emptyThread),
              }))}
            />
          </div>}
          {workspace && view === "library" && <Library key={workspace.id} workspace={workspace} canWrite={profile.role !== "Reader"} />}
          {admin && view === "analytics" && <Insights />}
          {admin && view === "access" && <AccessManagement workspaces={workspaces.data} />}
          {!workspace && !workspaces.error && (view === "assistant" || view === "library") && (
            <div className="wide-view">
              {workspaces.loading ? <p role="status">Cargando espacios…</p> : (
                <>
                  <h1>{admin ? "Crea tu primer espacio" : "Sin espacios asignados"}</h1>
                  <p className="page-summary">{admin ? "Organiza los documentos que tu equipo podrá consultar." : "Pide a la persona administradora que te asigne un espacio."}</p>
                  {admin && <button className="primary-button" type="button" onClick={() => setCreating(true)}>Crear espacio<Plus size={17} /></button>}
                </>
              )}
            </div>
          )}
        </main>
      </div>
      {admin && creating && <CreateWorkspace
        onClose={() => setCreating(false)}
        onCreated={(item) => { setSelected(item.id); workspaces.refresh(); setCreating(false); }}
      />}
    </div>
  );
}

function CreateWorkspace({ onClose, onCreated }: {
  onClose: () => void;
  onCreated: (item: Workspace) => void;
}) {
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      onCreated(await postJson<Workspace>("/api/workspaces", { name: name.trim() }));
    } catch (error) {
      setError(errorMessage(error));
      setSaving(false);
    }
  }

  return (
    <Dialog title="Crear espacio" onClose={onClose} busy={saving}>
      <form onSubmit={create}>
        <label className="field-label" htmlFor="workspace-name">Nombre del espacio</label>
        <input id="workspace-name" value={name} placeholder="Ej. Finanzas" minLength={2} maxLength={90} required
          onChange={(event) => setName(event.target.value)} disabled={saving} />
        {error && <ErrorNotice message={error} />}
        <div className="dialog-actions">
          <button type="button" className="secondary-button" onClick={onClose} disabled={saving}>Cancelar</button>
          <button type="submit" className="primary-button" disabled={saving || name.trim().length < 2}>{saving ? "Creando…" : "Crear espacio"}</button>
        </div>
      </form>
    </Dialog>
  );
}
