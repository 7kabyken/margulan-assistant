import type { ReactNode } from "react";

export function httpUrl(value: string | null) {
  if (!value || !/^https?:\/\//i.test(value) || /[\\\s]/u.test(value)) return null;
  try {
    const url = new URL(value);
    return url.username || url.password ? null : url.href;
  } catch {
    return null;
  }
}

export function SourceLink({ url, documentId, children }: { url: string | null; documentId?: string; children: ReactNode }) {
  const file = documentId && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(documentId)
    ? "/api/v1/documents/" + documentId + "/file" : null;
  const href = file && url === file ? file : httpUrl(url);
  return href ? <a href={href} target="_blank" rel="noopener noreferrer">{children} ↗</a> : null;
}
