import type { ChatResponse, Evidence, Source } from "../../shared/types/api";

export interface Citation {
  evidence: Evidence;
  source: Source;
  number: number;
}

export function citationsFor(response: ChatResponse): Citation[] {
  const sources = new Map(response.sources.map(source => [source.chunk_id, source]));
  return response.evidence.flatMap((evidence, index) => {
    const source = sources.get(evidence.chunk_id);
    return source ? [{ evidence, source, number: index + 1 }] : [];
  });
}

export function pageLabel(source: Source) {
  if (source.page_start === null) return source.page_end === null ? null : String(source.page_end);
  return source.page_end !== null && source.page_end !== source.page_start
    ? source.page_start + "–" + source.page_end : String(source.page_start);
}
