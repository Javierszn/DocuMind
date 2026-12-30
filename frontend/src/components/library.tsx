"use client";

import { Check, FileText, Files, ScanLine, Trash2, TriangleAlert, UploadCloud } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Dialog, DocumentDownload, ErrorNotice } from "@/components/ui";
import { errorMessage, number, request, shortDate, type DocumentItem, type Workspace } from "@/lib/api";
import { useResource } from "@/lib/use-resource";

const maxSize = 15 * 1024 * 1024;

function sizeLabel(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

export function Library({ workspace, canWrite }: { workspace: Workspace; canWrite: boolean }) {
  const documents = useResource<DocumentItem[]>(`/api/documents?workspaceId=${workspace.id}`);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState<string[]>([]);
  const [notices, setNotices] = useState<{ successes: number; errors: string[] }>();
  const [deleting, setDeleting] = useState<DocumentItem>();
  const [deleted, setDeleted] = useState<string>();
  const input = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  const uploadBusy = useRef(false);

  async function upload(files: File[]) {
    if (!canWrite || !files.length || uploadBusy.current) return;
    uploadBusy.current = true;
    setDeleted(undefined);
    setNotices(undefined);
    setUploading(files.map((file) => file.name));
    let successes = 0;
    const errors: string[] = [];
    for (const file of files) {
      try {
        if (!/\.(pdf|docx|md|txt)$/i.test(file.name)) throw new Error("Formato no admitido.");
        if (file.size > maxSize) throw new Error("Supera el límite de 15 MB.");
        const form = new FormData();
        form.set("workspaceId", workspace.id);
        form.set("file", file);
        await request<DocumentItem>("/api/documents", { method: "POST", body: form });
        successes += 1;
      } catch (error) {
        errors.push(`${file.name} · ${errorMessage(error)}`);
      } finally {
        setUploading((pending) => pending.slice(1));
      }
    }
    uploadBusy.current = false;
    setNotices({ successes, errors });
    documents.refresh();
  }

  function drop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    void upload(Array.from(event.dataTransfer.files));
  }

  return (
    <section className="wide-view" aria-labelledby="library-title">
      <div className="kicker"><Files size={17} aria-hidden="true" /> {workspace.name}</div>
      <h1 id="library-title">Biblioteca de documentos</h1>
      <p className="page-summary">{canWrite ? "Administra las fuentes que puede consultar el asistente en este espacio." : "Consulta y descarga las fuentes de este espacio."}</p>
      {canWrite && <div
        className={`upload-zone ${dragging ? "is-dragging" : ""}`}
        onDragEnter={(event) => {
          event.preventDefault();
          if (event.dataTransfer.types.includes("Files")) {
            dragDepth.current += 1;
            setDragging(true);
          }
        }}
        onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; }}
        onDragLeave={(event) => {
          event.preventDefault();
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (!dragDepth.current) setDragging(false);
        }}
        onDrop={drop}
      >
        <span className="upload-icon"><UploadCloud size={24} aria-hidden="true" /></span>
        <div>
          <h2>Arrastra tus archivos aquí</h2>
          <p>PDF, DOCX, MD y TXT · Hasta 15 MB por archivo</p>
        </div>
        <input
          ref={input} type="file" accept=".pdf,.docx,.md,.txt" multiple hidden
          onChange={(event) => {
            void upload(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <button className="secondary-button" type="button" disabled={uploading.length > 0} onClick={() => input.current?.click()}>
          {uploading.length ? "Indexando…" : "Seleccionar archivos"}
        </button>
      </div>}
      {notices && (
        <div className="upload-notices">
          {notices.successes > 0 && <p role="status" className="success-notice">
            <Check size={17} aria-hidden="true" />
            {notices.successes === 1 ? "Se indexó 1 documento." : `Se indexaron ${number.format(notices.successes)} documentos.`}
          </p>}
          {notices.errors.map((message, index) => <ErrorNotice key={index} message={message} />)}
        </div>
      )}
      {deleted && <p className="success-notice" role="status"><Check size={17} aria-hidden="true" /> Se eliminó {deleted}.</p>}
      <div className="table-section">
        <h2>Documentos del espacio {documents.data && <span className="count-label">{number.format(documents.data.length)}</span>}</h2>
        {documents.error && <ErrorNotice message={documents.error} retry={documents.refresh} />}
        {documents.loading && !documents.data && <p className="empty-table" role="status">Cargando documentos…</p>}
        {!!(documents.data?.length || uploading.length) &&
          <div className="table-scroll">
            <table>
              <thead><tr><th>Archivo</th><th>Estado</th><th>Fragmentos</th><th>Fecha de alta</th><th><span className="sr-only">Acciones</span></th></tr></thead>
              <tbody>
                {uploading.map((filename, index) => <tr key={`pending-${index}-${filename}`}>
                  <td><div className="file-name"><FileText size={18} aria-hidden="true" /><span>{filename}</span></div></td>
                  <td><span className="status-pill">Indexando</span></td><td>—</td><td>—</td><td />
                </tr>)}
                {documents.data?.map((item) => <tr key={item.id}>
                  <td>
                    <div className="file-name">
                      <FileText size={18} aria-hidden="true" />
                      <span><strong>{item.filename}</strong><small>{sizeLabel(item.sizeBytes)}</small></span>
                    </div>
                    {item.ocrWarning && <p className="ocr-warning"><TriangleAlert size={15} aria-hidden="true" />{item.ocrWarning}</p>}
                  </td>
                  <td><div className="status-list">{item.status === "ready" ? (
                    <span className="status-pill is-ready"><Check size={13} aria-hidden="true" /> Indexado</span>
                  ) : <span className="status-pill">Indexando</span>}
                    {item.ocrPages.length > 0 && <span className="status-pill ocr-status">
                      <ScanLine size={13} aria-hidden="true" /> OCR · {item.ocrPages.length} {item.ocrPages.length === 1 ? "página" : "páginas"}
                    </span>}
                  </div></td>
                  <td className="table-number">{number.format(item.chunkCount)}</td>
                  <td>{shortDate.format(new Date(item.createdAt))}</td>
                  <td><div className="table-actions">
                    {item.status === "ready" && <>
                      <DocumentDownload id={item.id} filename={item.filename} compact />
                      {canWrite && <button className="icon-button delete-button" type="button" aria-label={`Eliminar ${item.filename}`} title="Eliminar"
                        onClick={() => setDeleting(item)}>
                        <Trash2 size={16} aria-hidden="true" />
                      </button>}
                    </>}
                  </div></td>
                </tr>)}
              </tbody>
            </table>
          </div>
        }
        {documents.data?.length === 0 && uploading.length === 0 &&
          <p className="empty-table">{canWrite ? "Sube el primer documento para que el asistente pueda consultarlo." : "Este espacio todavía no tiene documentos."}</p>}
      </div>
      {canWrite && deleting && <RemoveDocument
        item={deleting} onClose={() => setDeleting(undefined)}
        onDeleted={() => { setDeleted(deleting.filename); setDeleting(undefined); documents.refresh(); }}
      />}
    </section>
  );
}

function RemoveDocument({ item, onClose, onDeleted }: {
  item: DocumentItem;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    setBusy(true);
    setError("");
    try {
      await request<void>(`/api/documents/${item.id}`, { method: "DELETE" });
      onDeleted();
    } catch (error) {
      setError(errorMessage(error));
      setBusy(false);
    }
  }

  return <Dialog title="Eliminar documento" onClose={onClose} busy={busy}>
    <p>Se eliminará <strong>{item.filename}</strong> y sus fragmentos dejarán de aparecer en las búsquedas.</p>
    {error && <ErrorNotice message={error} />}
    <div className="dialog-actions">
      <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>Cancelar</button>
      <button type="button" className="danger-button" onClick={() => void remove()} disabled={busy}>{busy ? "Eliminando…" : "Eliminar documento"}</button>
    </div>
  </Dialog>;
}
