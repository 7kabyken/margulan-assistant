import { useEffect, useRef, useState } from "react";
import { api } from "../../shared/api/client";
import type { ChatResponse, HistoryMessage } from "../../shared/types/api";

export const QUESTION_LIMIT = 2000;

export interface Turn {
  id: number;
  question: string;
  phase: "waiting" | "complete" | "failed" | "cancelled";
  response?: ChatResponse;
  error?: unknown;
  history: HistoryMessage[];
}

export function useChat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const sequence = useRef(0);
  const active = useRef<{ id: number; controller: AbortController } | null>(null);

  useEffect(() => () => active.current?.controller.abort(), []);

  function update(id: number, changes: Partial<Turn>) {
    setTurns(previous => previous.map(turn => turn.id === id ? { ...turn, ...changes } : turn));
  }

  async function send(turn: Turn) {
    const controller = new AbortController();
    active.current = { id: turn.id, controller };
    try {
      const response = await api.chat({ question: turn.question, history: turn.history }, controller.signal);
      if (!controller.signal.aborted) update(turn.id, { phase: "complete", response });
    } catch (error) {
      if (!controller.signal.aborted) update(turn.id, { phase: "failed", error });
    } finally {
      if (active.current?.controller === controller) active.current = null;
    }
  }

  function submit(input: string) {
    const question = input.trim();
    if (active.current || !question || Array.from(question).length > QUESTION_LIMIT) return false;
    const completed = turns.filter(turn => turn.phase === "complete");
    const history = completed.flatMap<HistoryMessage>(turn => {
      const clarification = turn.response?.clarification_question;
      return clarification ? [
        { role: "user", content: turn.question },
        { role: "assistant", content: Array.from(clarification).slice(0, QUESTION_LIMIT).join("") },
      ] : [{ role: "user", content: turn.question }];
    }).slice(-8);
    const turn: Turn = { id: ++sequence.current, question, history, phase: "waiting" };
    setTurns(previous => [...previous, turn]);
    void send(turn);
    return true;
  }

  function stop() {
    if (!active.current) return;
    const { id, controller } = active.current;
    active.current = null;
    controller.abort();
    update(id, { phase: "cancelled" });
  }

  function retry(turn: Turn) {
    if (active.current) return;
    update(turn.id, { phase: "waiting", error: undefined });
    void send(turn);
  }

  function clear() {
    stop();
    setTurns([]);
  }

  return { turns, submit, stop, retry, clear, waiting: turns.some(turn => turn.phase === "waiting") };
}
