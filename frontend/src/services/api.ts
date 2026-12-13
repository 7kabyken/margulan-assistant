import type { Health } from "../types/api";

export async function getHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch("/api/v1/health", { signal, cache: "no-store" });
  if (!response.ok && response.status !== 503) {
    throw new Error(`Health request failed (${response.status})`);
  }
  return response.json();
}
