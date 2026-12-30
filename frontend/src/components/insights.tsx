"use client";

import { BarChart3, CircleCheck, FileText, MessageSquareText } from "lucide-react";
import { ErrorNotice } from "@/components/ui";
import { number, percent, shortDate, type Analytics } from "@/lib/api";
import { useResource } from "@/lib/use-resource";

export function Insights() {
  const { data, error, loading, refresh } = useResource<Analytics>("/api/analytics");
  const maxCitations = data?.most_cited_documents[0]?.count ?? 1;
  const metrics = data ? [
    { label: "Documentos indexados", value: number.format(data.total_documents), icon: FileText },
    { label: "Consultas totales", value: number.format(data.total_queries), icon: MessageSquareText },
    { label: "Respondidas con fuentes", value: percent.format(data.grounded_rate), icon: CircleCheck },
  ] : [];

  return (
    <section className="wide-view" aria-labelledby="insights-title">
      <div className="kicker"><BarChart3 size={17} aria-hidden="true" /> Todos los espacios</div>
      <h1 id="insights-title">Analítica y brechas</h1>
      <p className="page-summary">Revisa la cobertura documental y encuentra qué guías hacen falta.</p>
      {error && <ErrorNotice message={error} retry={refresh} />}
      {loading && <p className="empty-table" role="status">Cargando analítica…</p>}
      {data && (
        <>
          <dl className="metric-grid">
            {metrics.map(({ label, value, icon: Icon }) => (
              <div key={label} className="metric">
                <dt><Icon size={17} aria-hidden="true" />{label}</dt><dd>{value}</dd>
              </div>
            ))}
          </dl>
          <section className="table-section">
            <h2>Documentos más citados</h2>
            {data.most_cited_documents.length ? (
              <ul className="citation-ranking">
                {data.most_cited_documents.map((item) => (
                  <li key={item.documentId}>
                    <FileText size={18} aria-hidden="true" /><strong>{item.documentTitle}</strong>
                    <span className="ranking-bar" aria-hidden="true"><span style={{ width: `${100 * item.count / maxCitations}%` }} /></span>
                    <span className="table-number">{number.format(item.count)} {item.count === 1 ? "consulta" : "consultas"}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="empty-table">Los documentos aparecerán aquí cuando respalden una respuesta.</p>}
          </section>
          <section className="table-section">
            <h2>Preguntas sin respuesta <span className="count-label">{number.format(data.total_gaps)}</span></h2>
            {data.knowledge_gaps.length ? (
              <>
                {data.total_gaps > data.knowledge_gaps.length && <p className="table-caption">Se muestran las {data.knowledge_gaps.length} consultas más recientes.</p>}
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Pregunta</th><th>Espacio</th><th>Fecha</th></tr></thead>
                    <tbody>{data.knowledge_gaps.map((item) => (
                      <tr key={item.queryId}><td><strong>{item.question}</strong></td><td>{item.workspaceName}</td><td>{shortDate.format(new Date(item.createdAt))}</td></tr>
                    ))}</tbody>
                  </table>
                </div>
              </>
            ) : <p className="empty-table">Todavía no hay consultas sin respaldo documental.</p>}
          </section>
        </>
      )}
    </section>
  );
}
