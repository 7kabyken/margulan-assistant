import { Icon } from "../../components/Icons";
import type { ActionStep, ChatResponse } from "../../shared/types/api";
import { citationsFor, type Citation } from "../sources/evidence";

const statusLabels: Record<ChatResponse["status"], string> = {
  answered: "Ответ по источникам",
  partial_answer: "Частичный ответ",
  clarification_required: "Требуется уточнение",
  insufficient_context: "Недостаточно данных",
  conflicting_sources: "Источники расходятся",
};

export function Answer({ response, onSelect }: { response: ChatResponse; onSelect: (citation: Citation) => void }) {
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

  function stepDetails(step: ActionStep) {
    return [
      step.deadline && "Срок · " + step.deadline,
      step.department && "Подразделение · " + step.department,
      step.required_documents.length > 0 && "Документы · " + step.required_documents.join(", "),
      ...step.conditions,
    ].filter(Boolean);
  }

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
      <h3>План действий</h3><ol>
        {[...response.action_plan].sort((a, b) => a.order - b.order).map(step => <li key={step.id}>
          <strong>{step.title}</strong>{links(step.evidence_ids)}<p>{step.description}</p>
          {stepDetails(step).map((detail, index) => <div className="small muted" key={index}>{detail}</div>)}
        </li>)}
      </ol>
    </div>}
  </article>;
}
