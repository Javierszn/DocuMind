"use client";

import {
  ArrowRight, ArrowUpRight, Braces, Check, CircleCheck, Coffee,
  FileText, Landmark, RotateCcw, ScanLine, ShieldCheck, ThumbsDown, ThumbsUp, TriangleAlert,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { BrandMark, DocumentDownload, ErrorNotice } from "@/components/ui";
import { errorMessage, percent, postJson, type Answer, type Citation, type Workspace } from "@/lib/api";

const operations = [
  { question: "¿Cuál es el tope de viáticos?", icon: Landmark },
  { question: "¿Cuántos días de vacaciones corresponden?", icon: FileText },
  { question: "¿Cuál es el horario del comedor?", icon: Coffee },
];
const security = [
  { question: "¿La autenticación multifactor es obligatoria?", icon: ShieldCheck },
  { question: "¿Cómo se reportan incidentes de seguridad?", icon: FileText },
  operations[2],
];

export type ConversationTurn = { id: string; question: string } & (
  { status: "pending" } | { status: "ready"; answer: Answer } | { status: "error"; message: string }
);
type ReadyTurn = Extract<ConversationTurn, { status: "ready" }>;
const maxTurns = 12;

export function Assistant({ workspace, turns, updateTurns, visible }: {
  workspace: Workspace;
  turns: ConversationTurn[];
  updateTurns: (update: (turns: ConversationTurn[]) => ConversationTurn[]) => void;
  visible: boolean;
}) {
  const [question, setQuestion] = useState("");
  const [picked, setPicked] = useState<{ turnId: string; index: number }>();
  const threadRef = useRef<HTMLDivElement>(null);
  const followThread = useRef(true);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const evidenceRef = useRef<HTMLElement>(null);
  const pending = turns.some((turn) => turn.status === "pending");
  const suggestions = workspace.name === "Operaciones y RH" ? operations
    : workspace.name === "Seguridad y TI" ? security : [];

  useEffect(() => {
    const thread = threadRef.current;
    if (visible && thread && followThread.current) thread.scrollTop = thread.scrollHeight;
  }, [turns, visible]);

  async function ask(nextQuestion: string, retryId?: string) {
    const clean = nextQuestion.trim();
    if (pending || clean.length < 3) return;
    const id = retryId ?? (globalThis.crypto.randomUUID?.() ?? Math.random().toString(36));
    const entry = { id, question: clean };
    const replace = (result: ConversationTurn) => updateTurns((current) =>
      current.map((turn) => turn.id === id ? result : turn),
    );
    const waiting = { ...entry, status: "pending" } as const;
    if (retryId) replace(waiting);
    else {
      followThread.current = true;
      updateTurns((current) => [...current.slice(1 - maxTurns), waiting]);
      setQuestion("");
      setPicked(undefined);
    }
    try {
      const result = await postJson<Answer>("/api/ask", { workspaceId: workspace.id, question: clean });
      replace({ ...entry, status: "ready", answer: result });
    } catch (error) {
      replace({ ...entry, status: "error", message: errorMessage(error) });
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void ask(question);
  }

  function pickCitation(turnId: string, index: number) {
    setPicked({ turnId, index });
    if (window.matchMedia("(max-width: 1050px)").matches) {
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      evidenceRef.current?.scrollIntoView({ block: "start", behavior: reduceMotion ? "instant" : "smooth" });
      evidenceRef.current?.focus({ preventScroll: true });
    }
  }

  function clearThread() {
    updateTurns(() => []);
    setPicked(undefined);
    setQuestion("");
    inputRef.current?.focus();
  }

  const ready = turns.filter((turn): turn is ReadyTurn => turn.status === "ready");
  const sourceTurn = ready.find((turn) => turn.id === picked?.turnId) ?? ready.at(-1);
  const answer = sourceTurn?.answer;
  const activeCitation = sourceTurn && sourceTurn.id === picked?.turnId
    ? picked.index : answer?.citations[0]?.index;
  const selected = answer?.citations.find((item) => item.index === activeCitation);

  return (
    <div className="assistant-grid">
      <section className="assistant-main" aria-labelledby="assistant-title">
        <div className="assistant-heading">
          <div className="kicker"><ScanLine size={17} aria-hidden="true" /> Consulta documental</div>
          <h1 id="assistant-title">Consulta tus documentos</h1>
          <p className="page-summary">
            Pregunta sobre políticas, procesos o guías internas y revisa el fragmento que respalda cada respuesta.
          </p>
        </div>
        <form className="question-form" onSubmit={submit}>
          <label htmlFor="question">Tu pregunta</label>
          <textarea
            id="question"
            ref={inputRef}
            placeholder="Escribe una pregunta sobre este espacio…"
            rows={3}
            maxLength={1200}
            minLength={3}
            required
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                event.preventDefault();
                void ask(question);
              }
            }}
          />
          <div className="question-actions">
            <span><ShieldCheck size={16} aria-hidden="true" /> Solo documentos del espacio activo</span>
            <button className="primary-button" type="submit" disabled={pending || question.trim().length < 3}>
              {pending ? "Consultando…" : "Consultar"}<ArrowRight size={17} aria-hidden="true" />
            </button>
          </div>
        </form>
        {turns.length > 0 && <section className="answer-region" aria-labelledby="thread-title">
          <div className="thread-heading">
            <h2 id="thread-title" className="eyebrow">Hilo de sesión</h2>
            <button type="button" className="text-button clear-thread" onClick={clearThread}>
              <RotateCcw size={14} aria-hidden="true" /> Limpiar hilo
            </button>
          </div>
          <div className="conversation-thread" ref={threadRef} role="log" aria-labelledby="thread-title"
            tabIndex={0} onScroll={(event) => {
              const thread = event.currentTarget;
              followThread.current = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 36;
            }}>
            {turns.map((turn) => (
              <div className="conversation-turn" key={turn.id}>
                <div className="user-turn"><span className="eyebrow">Tú</span><p>{turn.question}</p></div>
                {turn.status === "pending" && <p className="pending-message">
                  <span className="connection-dot is-online" /> Consultando {workspace.name}…
                </p>}
                {turn.status === "error" && <ErrorNotice message={turn.message}
                  retry={pending ? undefined : () => void ask(turn.question, turn.id)} />}
                {turn.status === "ready" && <AnswerCard
                  answer={turn.answer}
                  active={sourceTurn?.id === turn.id ? activeCitation : undefined}
                  onCitation={(index) => pickCitation(turn.id, index)}
                />}
              </div>
            ))}
          </div>
        </section>}
        {suggestions.length > 0 && (
          <section className="suggestions" aria-labelledby="suggestions-title">
            <h2 id="suggestions-title" className="eyebrow">Preguntas rápidas</h2>
            <div className="suggestion-list">
              {suggestions.map(({ question: text, icon: Icon }) => (
                <button className="question-chip" type="button" key={text} disabled={pending} onClick={() => void ask(text)}>
                  <Icon size={16} aria-hidden="true" /><span>{text}</span>
                  <ArrowUpRight className="chip-arrow" size={14} aria-hidden="true" />
                </button>
              ))}
            </div>
          </section>
        )}
      </section>
      <aside ref={evidenceRef} id="fuentes" tabIndex={-1} className="evidence" aria-labelledby="evidence-title">
        <div className="evidence-inner">
          <div className="evidence-heading">
            <span className="evidence-icon"><FileText size={19} aria-hidden="true" /></span>
            <div><h2 id="evidence-title">Fuente y contexto</h2><p>Evidencia de la respuesta</p></div>
            {answer && <span className="source-count" aria-label={`${answer.citations.length} fuentes`}>{String(answer.citations.length).padStart(2, "0")}</span>}
          </div>
          <div className="evidence-content" aria-live="polite">
            {selected ? (
              <>
                {sourceTurn && <p className="evidence-question">{sourceTurn.question}</p>}
                {sourceTurn && answer && answer.citations.length > 1 && <div className="source-tabs" aria-label="Citas">
                  {answer.citations.map((item) => (
                    <CitationButton key={item.index} index={item.index} active={item.index === activeCitation} onClick={() => setPicked({ turnId: sourceTurn.id, index: item.index })} />
                  ))}
                </div>}
                <SourceCard key={`${sourceTurn?.id}-${selected.index}`} citation={selected} />
              </>
            ) : (
              <div className="evidence-placeholder">
                <div className="paper-illustration" aria-hidden="true">
                  <div className="paper-back" />
                  <div className="paper-front">
                    <div className="paper-title"><FileText size={14} /><span /></div>
                    <div className="paper-rule" />
                    <div className="paper-quote"><span /><span /><span /></div>
                    <div className="paper-rule paper-short" />
                  </div>
                  <span className="paper-bracket"><Braces size={20} /></span>
                </div>
                <h3>{answer?.kind === "query" && !answer.grounded ? "Sin citas para esta consulta" : "Tus fuentes aparecerán aquí"}</h3>
                <p>{answer?.kind === "query" && !answer.grounded ? "La búsqueda no encontró un fragmento que respalde una respuesta." : "Abre una cita del hilo para ver su ubicación, el fragmento original y el archivo."}</p>
              </div>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}

function CitationButton({ index, active, onClick }: { index: number; active: boolean; onClick: () => void }) {
  return <button
    type="button" className="citation-button" aria-label={`Ver cita ${index}`}
    aria-controls="fuentes" aria-pressed={active} onClick={onClick}
  >[{index}]</button>;
}

function SourceCard({ citation }: { citation: Citation }) {
  return (
    <article className="source-card enter-evidence">
      <div className="source-overline">
        <span className="citation-label">[{citation.index}]</span>
        <span className="eyebrow">Fragmento citado</span>
      </div>
      <h3>{citation.documentTitle}</h3>
      <div className="source-meta">
        <span title={citation.pageOrSection}>{citation.pageNumber === null ? citation.pageOrSection : `pág. ${citation.pageNumber}`}</span>
        <span title="Puntuación de relevancia">{percent.format(citation.score)} relevancia</span>
      </div>
      <blockquote>{citation.excerpt}</blockquote>
      <DocumentDownload id={citation.documentId} filename={citation.documentTitle} />
    </article>
  );
}

function AnswerCard({ answer, active, onCitation }: {
  answer: Answer;
  active?: number;
  onCitation: (index: number) => void;
}) {
  const [vote, setVote] = useState<boolean>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function sendFeedback(helpful: boolean) {
    if (answer.kind !== "query") return;
    setSaving(true);
    setError("");
    try {
      await postJson<void>(`/api/queries/${answer.queryId}/feedback`, { helpful });
      setVote(helpful);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <article className="answer-card enter-evidence">
      <header className="answer-heading">
        <BrandMark />
        <h3>DocuMind</h3>
      </header>
      {answer.kind === "query" && <div className={`verification ${answer.grounded ? "verified" : "unverified"}`}>
        {answer.grounded ? <CircleCheck size={15} aria-hidden="true" /> : <TriangleAlert size={15} aria-hidden="true" />}
        {answer.grounded ? "Verificado en documentos" : "Sin respaldo documental"}
      </div>}
      <div className="answer-text">
        {answer.answer.split("\n\n").map((paragraph, index) => {
          if (answer.kind === "catalog" && paragraph.startsWith("• ")) {
            return <ul className="catalog-list" key={index}>{paragraph.split("\n").map((line, item) => (
              <li key={item}>{line.slice(2)}</li>
            ))}</ul>;
          }
          const marker = paragraph.match(/^([\s\S]*) \[(\d+)\]$/);
          const citation = marker && answer.citations.find((item) => item.index === Number(marker[2]));
          return <p key={index}>{citation ? marker?.[1] : paragraph}
            {citation && <> <CitationButton index={citation.index} active={active === citation.index} onClick={() => onCitation(citation.index)} /></>}
          </p>;
        })}
      </div>
      {answer.kind === "query" && <div className="feedback">
        <span>¿Te ayudó esta respuesta?</span>
        <button type="button" className="feedback-button" disabled={saving} aria-pressed={vote === true} onClick={() => void sendFeedback(true)}><ThumbsUp size={14} aria-hidden="true" /> Útil</button>
        <button type="button" className="feedback-button" disabled={saving} aria-pressed={vote === false} onClick={() => void sendFeedback(false)}><ThumbsDown size={14} aria-hidden="true" /> No útil</button>
        {vote !== undefined && <span className="feedback-saved"><Check size={14} aria-hidden="true" /> Guardado</span>}
      </div>}
      {error && <ErrorNotice message={error} />}
    </article>
  );
}
