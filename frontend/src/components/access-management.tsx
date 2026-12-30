"use client";

import { Check, Pencil, Plus, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Dialog, ErrorNotice } from "@/components/ui";
import { errorMessage, postJson, type Role, type User, type Workspace } from "@/lib/api";
import { useResource } from "@/lib/use-resource";

export function AccessManagement({ workspaces }: { workspaces?: Workspace[] }) {
  const users = useResource<User[]>("/api/users");
  const [editing, setEditing] = useState<User | "new">();
  const [notice, setNotice] = useState("");
  const byId = new Map(workspaces?.map((space) => [space.id, space.name]));

  function saved(user: User) {
    setNotice(editing === "new" ? `Cuenta creada para ${user.full_name}.` : `Espacios actualizados para ${user.full_name}.`);
    setEditing(undefined);
    users.refresh();
  }

  return <section className="wide-view" aria-labelledby="access-title">
    <div className="kicker"><ShieldCheck size={17} aria-hidden="true" /> Administración</div>
    <div className="page-heading-actions">
      <div>
        <h1 id="access-title">Accesos</h1>
        <p className="page-summary">Crea cuentas y asigna los espacios que cada persona puede consultar.</p>
      </div>
      <button className="primary-button" type="button" disabled={!workspaces} onClick={() => setEditing("new")}>
        <Plus size={17} aria-hidden="true" />Crear cuenta
      </button>
    </div>
    {notice && <p className="success-notice enter-evidence" role="status"><Check size={17} aria-hidden="true" />{notice}</p>}
    <div className="table-section">
      <h2>Cuentas {users.data && <span className="count-label">{users.data.length}</span>}</h2>
      {users.error && <ErrorNotice message={users.error} retry={users.refresh} />}
      {users.loading && !users.data && <p className="empty-table" role="status">Cargando cuentas…</p>}
      {users.data && <div className="table-scroll">
        <table>
          <thead><tr><th>Persona</th><th>Rol</th><th>Espacios</th><th><span className="sr-only">Acciones</span></th></tr></thead>
          <tbody>{users.data.map((user) => <tr key={user.id}>
            <td><span className="account-name"><strong>{user.full_name}</strong><small>{user.email}</small></span></td>
            <td><span className="role-label">{user.role}</span>{!user.is_active && <span className="inactive-account">Inactiva</span>}</td>
            <td>{user.role === "Admin" ? "Todos los espacios" : (
              <div className="membership-list">
                {user.workspace_ids.length ? user.workspace_ids.map((id) => (
                  <span key={id}>{byId.get(id) ?? "Espacio asignado"}</span>
                )) : <span>Sin espacios asignados</span>}
              </div>
            )}</td>
            <td>{user.role !== "Admin" && <div className="table-actions">
              <button type="button" className="secondary-button membership-edit" disabled={!workspaces}
                aria-label={`Editar espacios de ${user.full_name}`} onClick={() => setEditing(user)}>
                <Pencil size={14} aria-hidden="true" />Editar espacios
              </button>
            </div>}</td>
          </tr>)}</tbody>
        </table>
      </div>}
    </div>
    {editing && workspaces && <AccountForm
      account={editing === "new" ? undefined : editing}
      workspaces={workspaces}
      close={() => setEditing(undefined)}
      onSaved={saved}
    />}
  </section>;
}

function AccountForm({ account, workspaces, close, onSaved }: {
  account?: User;
  workspaces: Workspace[];
  close: () => void;
  onSaved: (user: User) => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>(account?.role ?? "Reader");
  const [assigned, setAssigned] = useState(account?.workspace_ids ?? []);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!account && new TextEncoder().encode(password).length > 72) {
      setError("La contraseña debe tener un máximo de 72 bytes.");
      return;
    }
    setSaving(true);
    const workspace_ids = role === "Admin" ? [] : assigned;
    try {
      const result = account
        ? await postJson<User>(`/api/users/${account.id}/workspaces`, { workspace_ids }, undefined, "PATCH")
        : await postJson<User>("/api/users", { full_name: name.trim(), email: email.trim(), password, role, workspace_ids });
      onSaved(result);
    } catch (error) {
      setError(errorMessage(error));
      setSaving(false);
    }
  }

  return <Dialog title={account ? "Editar espacios" : "Crear cuenta"} onClose={close} busy={saving}>
    <form className="account-form" onSubmit={save}>
      {account ? <p className="account-name"><strong>{account.full_name}</strong><small>{account.email}</small></p> : <>
        <label className="field-label" htmlFor="account-name">Nombre completo</label>
        <input id="account-name" autoComplete="off" value={name} minLength={2}
          maxLength={120} required onChange={(event) => setName(event.target.value)} />
        <label className="field-label" htmlFor="account-email">Correo electrónico</label>
        <input id="account-email" type="email" autoComplete="off" value={email} maxLength={254}
          required onChange={(event) => setEmail(event.target.value)} />
        <label className="field-label" htmlFor="account-password">Contraseña</label>
        <input id="account-password" type="password" autoComplete="new-password" value={password}
          minLength={12} maxLength={72} required onChange={(event) => setPassword(event.target.value)} />
        <label className="field-label" htmlFor="account-role">Rol</label>
        <select id="account-role" value={role} onChange={(event) => setRole(event.target.value as Role)}>
          <option value="Reader">Reader · Consulta y descarga</option>
          <option value="Editor">Editor · Gestión de documentos</option>
          <option value="Admin">Admin · Administración</option>
        </select>
      </>}
      {role === "Admin" ? <p className="membership-help">Las cuentas Admin tienen acceso a todos los espacios.</p> : (
        <fieldset className="membership-field">
          <legend className="field-label">Espacios permitidos</legend>
          {workspaces.length === 0 && <p className="membership-help">Aún no hay espacios disponibles.</p>}
          {workspaces.map((workspace) => <label key={workspace.id} className="membership-choice">
            <input type="checkbox" checked={assigned.includes(workspace.id)} onChange={(event) => {
              const checked = event.target.checked;
              setAssigned((previous) => checked ? [...previous, workspace.id] : previous.filter((id) => id !== workspace.id));
            }} />
            {workspace.name}
          </label>)}
        </fieldset>
      )}
      {error && <ErrorNotice message={error} />}
      <div className="dialog-actions">
        <button className="secondary-button" type="button" onClick={close} disabled={saving}>Cancelar</button>
        <button className="primary-button" type="submit" disabled={saving}>
          {saving ? "Guardando…" : account ? "Guardar espacios" : "Crear cuenta"}
        </button>
      </div>
    </form>
  </Dialog>;
}
