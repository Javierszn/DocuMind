"use client";

import { AlertCircle, ArrowDownToLine, BookOpen, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { downloadFile, errorMessage } from "@/lib/api";

export function BrandMark({ className = "" }: { className?: string }) {
  return <span className={`brand-mark ${className}`} aria-hidden="true"><BookOpen size={20} /></span>;
}

export function ErrorNotice({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="error-notice" role="alert">
      <AlertCircle size={17} aria-hidden="true" />
      <span>{message}</span>
      {retry && <button type="button" className="text-button" onClick={retry}>Reintentar</button>}
    </div>
  );
}

export function DocumentDownload({ id, filename, compact = false }: {
  id: string;
  filename: string;
  compact?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function download() {
    setError("");
    setBusy(true);
    try {
      await downloadFile(id, filename);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return <div className={compact ? "compact-download" : undefined}>
    <button
      type="button" className={compact ? "icon-button" : "secondary-button source-download"}
      aria-label={compact ? `Descargar ${filename}` : undefined}
      title={compact ? "Descargar original" : undefined}
      disabled={busy} onClick={() => void download()}
    >
      <ArrowDownToLine size={17} aria-hidden="true" />
      {!compact && (busy ? "Descargando…" : "Descargar original")}
    </button>
    {error && <ErrorNotice message={error} />}
  </div>;
}

export function Dialog({ title, children, onClose, busy = false }: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  busy?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      className="dialog"
    >
      <div className="dialog-heading">
        <h2 id={titleId}>{title}</h2>
        <button type="button" className="icon-button" aria-label="Cerrar" onClick={onClose} disabled={busy}>
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      {children}
    </dialog>
  );
}
