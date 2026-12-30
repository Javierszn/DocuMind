"use client";

import { ArrowRight, FileText, KeyRound, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { DocuMind } from "@/components/documind";
import { BrandMark, ErrorNotice } from "@/components/ui";
import {
  errorMessage, postJson, request, saveSession, sessionExpired, sessionToken,
  type LoginResult, type Profile,
} from "@/lib/api";
import { useResource } from "@/lib/use-resource";

type Credentials = { email: string; password: string };

const demoAccounts = [
  { name: "Admin", scope: "Todos los espacios", email: "admin@documind.demo", password: "DemoAdmin!2026" },
  { name: "Editor RH", scope: "Operaciones y RH", email: "rh@documind.demo", password: "DemoEditor!2026" },
  { name: "Lector TI", scope: "Seguridad y TI", email: "lector@documind.demo", password: "DemoLector!2026" },
];

export function AuthGate() {
  const [profile, setProfile] = useState<Profile | null | undefined>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [entered, setEntered] = useState(false);
  const [signedOut, setSignedOut] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    function expire() {
      setError("");
      setSignedOut("Tu sesión terminó. Inicia sesión para continuar.");
      setProfile(null);
    }
    window.addEventListener(sessionExpired, expire);
    const activeToken = sessionToken();
    async function restore() {
      if (!activeToken) return null;
      return request<Profile>("/api/auth/me", { signal: controller.signal });
    }
    void restore().then(
      (result) => {
        if (!controller.signal.aborted && sessionToken() === activeToken) setProfile(result);
      },
      (error: unknown) => {
        if (!controller.signal.aborted && sessionToken() === activeToken) setError(errorMessage(error));
      },
    );
    return () => {
      window.removeEventListener(sessionExpired, expire);
      controller.abort();
    };
  }, [revision]);

  function logout() {
    saveSession(null);
    setEntered(false);
    setError("");
    setSignedOut("");
    setProfile(null);
  }

  if (profile === undefined) {
    return <main className="session-check">
      <BrandMark />
      {error ? <>
        <ErrorNotice message={error} retry={() => { setError(""); setRevision((value) => value + 1); }} />
        <button className="text-button" type="button" onClick={logout}>Volver al inicio de sesión</button>
      </> : <p role="status">Comprobando sesión…</p>}
    </main>;
  }
  if (!profile) {
    return <LoginView notice={signedOut} onLogin={(result) => {
      saveSession(result.access_token);
      setEntered(true);
      setProfile(result.profile);
    }} />;
  }
  return <div className={entered ? "enter-session" : undefined}>
    <DocuMind key={profile.id} profile={profile} onLogout={logout} focusOnEntry={entered} />
  </div>;
}

function LoginView({ notice, onLogin }: { notice: string; onLogin: (result: LoginResult) => void }) {
  const demo = useResource<{ enabled: boolean }>("/api/auth/demo");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");

  async function login(credentials: Credentials, trigger: string) {
    if (pending) return;
    setPending(trigger);
    setError("");
    try {
      onLogin(await postJson<LoginResult>("/api/auth/login", credentials));
    } catch (error) {
      setError(errorMessage(error));
      setPending("");
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void login({ email: email.trim(), password }, "form");
  }

  return (
    <div className="login-shell">
      <header className="login-header">
        <div className="brand"><BrandMark /><span><strong>DocuMind</strong><small>Conocimiento interno</small></span></div>
      </header>
      <main className={`login-layout ${demo.data?.enabled || demo.loading ? "login-with-demo" : ""}`}>
        <section className="login-form-card" aria-labelledby="login-title">
          <div className="kicker"><KeyRound size={17} aria-hidden="true" /> Acceso al espacio de trabajo</div>
          <h1 id="login-title">Inicia sesión</h1>
          <p className="page-summary">Consulta las políticas y fuentes de los espacios asignados a tu cuenta.</p>
          {notice && <p className="session-notice" role="status">{notice}</p>}
          <form className="account-form" onSubmit={submit}>
            <label className="field-label" htmlFor="login-email">Correo electrónico</label>
            <input id="login-email" type="email" autoComplete="username" required maxLength={254}
              value={email} onChange={(event) => setEmail(event.target.value)} />
            <label className="field-label" htmlFor="login-password">Contraseña</label>
            <input id="login-password" type="password" autoComplete="current-password" required maxLength={72}
              value={password} onChange={(event) => setPassword(event.target.value)} />
            <button className="primary-button" type="submit" disabled={!!pending}>
              {pending === "form" ? "Ingresando…" : "Iniciar sesión"}<ArrowRight size={17} aria-hidden="true" />
            </button>
            {error && <ErrorNotice message={error} />}
          </form>
        </section>
        {demo.data?.enabled && <aside className="demo-panel" aria-labelledby="demo-title">
          <div className="demo-heading">
            <span className="evidence-icon"><FileText size={19} aria-hidden="true" /></span>
            <h2 id="demo-title">Accesos rápidos demo</h2>
          </div>
          {demoAccounts.map(({ name, scope, ...credentials }) => (
            <button type="button" className="demo-account" key={name} disabled={!!pending}
              aria-label={`Entrar como ${name}`} onClick={() => void login(credentials, name)}>
              <span><strong>{name}</strong><small>{scope}</small></span>
              {pending === name ? <small role="status">Ingresando…</small> : <ArrowRight size={18} aria-hidden="true" />}
            </button>
          ))}
          <p className="demo-note"><ShieldCheck size={16} aria-hidden="true" /> Cada cuenta muestra sus espacios y acciones permitidas.</p>
        </aside>}
      </main>
    </div>
  );
}
