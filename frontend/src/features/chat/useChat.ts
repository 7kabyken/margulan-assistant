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

export function useChat(operatorToken: string) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const sequence = useRef(0);
  const active = useRef<{ id: number; controller: AbortController; debug: boolean } | null>(null);

  useEffect(() => () => active.current?.controller.abort(), []);
  useEffect(() => {
    const pending = active.current;
    if (pending?.debug) {
      active.current = null;
      pending.controller.abort();
    }
    setTurns(previous => previous.map(turn => {
      if (pending?.debug && pending.id === turn.id) return { ...turn, phase: "cancelled" };
      return turn.response?.debug ? { ...turn, response: { ...turn.response, debug: null } } : turn;
    }));
  }, [operatorToken]);

  function update(id: number, changes: Partial<Turn>) {
    setTurns(previous => previous.map(turn => turn.id === id ? { ...turn, ...changes } : turn));
  }

  async function send(turn: Turn, inspect: boolean) {
    const controller = new AbortController();
    const debug = inspect && Boolean(operatorToken);
    active.current = { id: turn.id, controller, debug };
    try {
      const body = { question: turn.question, history: turn.history, ...(debug && { include_debug: true }) };
      const response = await api.chat(body, controller.signal, debug ? operatorToken : undefined);
      if (active.current?.controller === controller) update(turn.id, { phase: "complete", response });
    } catch (error) {
      if (active.current?.controller === controller) update(turn.id, { phase: "failed", error });
    } finally {
      if (active.current?.controller === controller) active.current = null;
    }
  }

  function submit(input: string, inspect = false) {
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
    void send(turn, inspect);
    return true;
  }

  function stop() {
    if (!active.current) return;
    const { id, controller } = active.current;
    active.current = null;
    controller.abort();
    update(id, { phase: "cancelled" });
  }

  function retry(turn: Turn, inspect = false) {
    if (active.current) return;
    update(turn.id, { phase: "waiting", error: undefined });
    void send(turn, inspect);
  }

  function clear() {
    stop();
    setTurns([]);
  }

  return { turns, submit, stop, retry, clear, waiting: turns.some(turn => turn.phase === "waiting") };
}
