import { useState } from "react";
import { Icon } from "../../components/Icons";
import type { ActionStep, ChatResponse } from "../../shared/types/api";
import { citationsFor, type Citation } from "../sources/evidence";
import { InspectorTrace } from "./Inspector";

const statusLabels: Record<ChatResponse["status"], string> = {
  answered: "Ответ по источникам",
  partial_answer: "Частичный ответ",
  clarification_required: "Требуется уточнение",
  insufficient_context: "Недостаточно данных",
  conflicting_sources: "Источники расходятся",
};

export function Answer({ response, onSelect, showDebug }: {
  response: ChatResponse; onSelect: (citation: Citation) => void; showDebug: boolean;
}) {
  const citations = citationsFor(response);
  const refsById = new Map(citations.map(citation => [citation.evidence.id, citation]));
  function links(ids: string[]) {
    return ids.map(id => {
      const citation = refsById.get(id);
      return citation && <button key={id} type="button" className="citation"
        aria-label={"Открыть доказательство " + citation.number} onClick={() => onSelect(citation)}>{citation.number}</button>;
    });
  }

  // RAGService composes answer from complete claim texts, preserving the surrounding scope and freshness notes.
  const parts: { text: string; refs: string[] }[] = [];
  const unmatched = [];
  let cursor = 0;
  for (const claim of response.claims) {
    const start = response.answer.indexOf(claim.text, cursor);
    if (start < 0) {
      unmatched.push(claim);
      continue;
    }
    parts.push({ text: response.answer.slice(cursor, start), refs: [] }, { text: claim.text, refs: claim.evidence_ids });
    cursor = start + claim.text.length;
  }
  parts.push({ text: response.answer.slice(cursor), refs: [] });
  const separateQuestion = response.clarification_question && !response.answer.includes(response.clarification_question);
  const missing = response.missing_information.filter(item => !response.clarification_question?.includes(item));

  return <article className="answer">
    <header className="answer-heading">
      <span className="tile-icon"><Icon name="spark" /></span>
      <strong>Margulan Assistant</strong><span className={"badge " + response.status}>{statusLabels[response.status]}</span>
    </header>
    <div className="response-text">{parts.map(({ text, refs }, index) =>
      <span key={index}>{text}{links(refs)}</span>)}</div>
    {unmatched.length > 0 && <details className="fragment">
      <summary>Утверждения и доказательства</summary>
      <ul>{unmatched.map(claim => <li key={claim.id}>{claim.text}{links(claim.evidence_ids)}</li>)}</ul>
    </details>}
    {separateQuestion && <p>{response.clarification_question}</p>}
    {missing.length > 0 && <div className="answer-divider">
      <h3>Чего не хватает</h3><ul>{missing.map(item => <li key={item}>{item}</li>)}</ul>
    </div>}
    {response.action_plan.length > 0 && <div className="answer-divider">
      <h3>План действий</h3>
      <ActionChecklist key={response.request_id} requestId={response.request_id}
        steps={response.action_plan} links={links} />
    </div>}
    {showDebug && response.debug && <InspectorTrace debug={response.debug} requestId={response.request_id} />}
  </article>;
}

function ActionChecklist({ requestId, steps, links }: {
  requestId: string; steps: ActionStep[]; links: (ids: string[]) => React.ReactNode;
}) {
  const storageKey = "margulan.journey." + requestId;
  const [checked, setChecked] = useState(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
      if (Array.isArray(saved)) return new Set(steps.filter(step => saved.includes(step.id)).map(step => step.id));
    } catch { /* Storage may be blocked. */ }
    return new Set<string>();
  });
  function mark(id: string, done: boolean) {
    const next = new Set(checked);
    if (done) next.add(id);
    else next.delete(id);
    setChecked(next);
    try {
      if (next.size) localStorage.setItem(storageKey, JSON.stringify([...next]));
      else localStorage.removeItem(storageKey);
    } catch { /* The checkbox still works in memory. */ }
  }
  return <ol className="journey-list">
    {[...steps].sort((a, b) => a.order - b.order).map(step => <li key={step.id} value={step.order}>
      <div className="journey-heading">
        <label className="check"><input type="checkbox" checked={checked.has(step.id)}
          onChange={event => mark(step.id, event.target.checked)} />{step.title}</label>
        {links(step.evidence_ids)}
      </div>
      <p>{step.description}</p>
      <ul className="small muted">
        {step.deadline && <li>Срок · {step.deadline}</li>}
        {step.department && <li>Подразделение · {step.department}</li>}
        {step.required_documents.length > 0 && <li>Документы · {step.required_documents.join(", ")}</li>}
        {step.conditions.map(condition => <li key={condition}>Условие · {condition}</li>)}
      </ul>
    </li>)}
  </ol>;
}
