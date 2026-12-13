import { useLayoutEffect, useRef } from "react";
import { Dialog } from "../../shared/ui/Dialog";
import { SourceLink } from "../../shared/ui/Link";
import { temporalLabels } from "../../shared/ui/labels";
import { pageLabel, type Citation } from "./evidence";
import { Icon } from "../../components/Icons";

function SourceContent({ citation }: { citation: Citation }) {
  const { source, evidence } = citation;
  const text = Array.from(source.text);
  const [start, end] = [evidence.char_start, evidence.char_end];
  const excerpt = text.slice(start, end).join("");
  const highlight = start >= 0 && end <= text.length && start < end && excerpt === evidence.quote;
  const pages = pageLabel(source);
  const localFile = source.url === "/api/v1/documents/" + source.document_id + "/file";
  return <div className="source-content">
    <h3>{source.title}</h3>
    <dl className="metadata">
      {pages && <><dt>Страница</dt><dd>{pages}</dd></>}
      {source.clause && <><dt>Пункт</dt><dd>{source.clause}</dd></>}
      {source.version && <><dt>Версия</dt><dd>{source.version}</dd></>}
      <dt>Актуальность</dt><dd>{temporalLabels[source.temporal_status]}</dd>
    </dl>
    <h4>Цитата из индексированного документа</h4>
    <blockquote>{evidence.quote}</blockquote>
    <p><SourceLink url={source.url} documentId={source.document_id}>
      {localFile ? "Открыть доступную копию" : "Открыть первоисточник"}
    </SourceLink></p>
    <details className="fragment">
      <summary>Полный фрагмент</summary>
      <p>{highlight ? <>{text.slice(0, start).join("")}<mark>{excerpt}</mark>{text.slice(end).join("")}</> : source.text}</p>
    </details>
  </div>;
}

export function SourceExplorer({ citations, selected, onSelect, onClose, narrow }: {
  citations: Citation[]; selected: Citation | null; onSelect: (citation: Citation) => void;
  onClose: () => void; narrow: boolean;
}) {
  const back = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (selected && !narrow) back.current?.focus();
  }, [selected, narrow]);

  if (narrow) return selected && <Dialog title="Доказательство" onClose={onClose} drawer>
    <SourceContent key={selected.evidence.id} citation={selected} />
  </Dialog>;

  return <aside className="source-aside" aria-labelledby="source-heading">
    <section className="panel source-panel">
      <div className="section-heading"><span className="tile-icon"><Icon name="sources" /></span><h2 id="source-heading">Источники</h2></div>
      {selected ? <>
        <button className="text-button source-back" ref={back} type="button" onClick={onClose}>← К списку источников</button>
        <SourceContent key={selected.evidence.id} citation={selected} />
      </> : citations.length ? <ul className="source-list">
        {citations.map(citation => <li key={citation.evidence.id}>
          <button type="button" onClick={() => onSelect(citation)}>
            <span className="citation-number">{citation.number}</span>
            <span>{citation.source.title}</span><span aria-hidden="true">↗</span>
          </button>
        </li>)}
      </ul> : <p className="muted small">Подтверждающие фрагменты появятся после ответа по документам.</p>}
    </section>
  </aside>;
}
