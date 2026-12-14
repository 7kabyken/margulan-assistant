import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../components/Icons";
import { Answer } from "../features/chat/Answer";
import { InspectorControls } from "../features/chat/Inspector";
import { QUESTION_LIMIT, type useChat } from "../features/chat/useChat";
import { citationsFor, type Citation } from "../features/sources/evidence";
import { SourceExplorer } from "../features/sources/SourceExplorer";
import { ErrorNotice } from "../shared/ui/ErrorNotice";

const prompts = [
  { label: "Учебный процесс", teaser: "Сколько минут длится академический час?",
    question: "Сколько минут длится один академический час по всем видам учебной работы в гражданском вузе?" },
  { label: "Стипендии", teaser: "За какие оценки дают государственную стипендию?",
    question: "При каких оценках по итогам сессии студенту, который учится по государственному образовательному заказу, назначают государственную стипендию?" },
  { label: "Дом студентов", teaser: "Куда подать заявку на место в Доме студентов?",
    question: "Где первокурсник Margulan University подаёт заявку в Дом студентов и каким способом её подают студенты со второго по четвёртый курс?" },
  { label: "Мобильность", teaser: "Какие документы подготовить для академической мобильности?",
    question: "Какие документы нужно подготовить для участия в исходящей академической мобильности?" },
];

const narrowQuery = "(max-width: 950px)";
export function AssistantPage({ chat, focusComposer, operatorToken, setOperatorToken }: {
  chat: ReturnType<typeof useChat>; focusComposer: boolean;
  operatorToken: string; setOperatorToken: (token: string) => void;
}) {
  const [question, setQuestion] = useState("");
  const [selected, setSelected] = useState<Citation | null>(null);
  const [narrow, setNarrow] = useState(() => matchMedia(narrowQuery).matches);
  const [inspect, setInspect] = useState(false);
  const feed = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const sourceTrigger = useRef<HTMLElement | null>(null);
  const pinned = useRef(true);
  const isNewChat = useRef(focusComposer);
  const size = Array.from(question.trim()).length;
  const response = chat.turns.at(-1)?.response;
  const citations = response ? citationsFor(response) : [];

  useEffect(() => {
    const media = matchMedia(narrowQuery);
    const change = () => setNarrow(media.matches);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    if (isNewChat.current) composer.current?.focus();
  }, []);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const style = document.documentElement.style;
    const resize = () => {
      if (viewport.scale === 1) style.setProperty("--chat-viewport-height", viewport.height + "px");
    };
    resize();
    viewport.addEventListener("resize", resize);
    return () => {
      viewport.removeEventListener("resize", resize);
      style.removeProperty("--chat-viewport-height");
    };
  }, []);
  useLayoutEffect(() => {
    const element = feed.current;
    if (element && pinned.current) element.scrollTop = element.scrollHeight;
  }, [chat.turns]);

  function submit(value: string) {
    if (chat.submit(value, inspect)) {
      setQuestion("");
      setSelected(null);
      pinned.current = true;
    }
  }

  function openSource(citation: Citation) {
    sourceTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setSelected(citation);
  }

  function closeSource() {
    setSelected(null);
    requestAnimationFrame(() => {
      if (sourceTrigger.current?.isConnected) sourceTrigger.current.focus();
      else feed.current?.querySelector<HTMLElement>(".citation")?.focus();
    });
  }

  return <div className="chat-layout wrap">
    <section className="chat-column" aria-label="Диалог">
      <div className="feed" ref={feed} onScroll={event => {
        const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
        pinned.current = scrollHeight - scrollTop - clientHeight < 80;
      }}>
        <InspectorControls token={operatorToken} setToken={setOperatorToken} enabled={inspect} setEnabled={setInspect} />
        {chat.turns.length === 0 ? <div className="welcome">
          <span className="welcome-icon"><Icon name="spark" /></span>
          <h1>Чем могу помочь?</h1>
          <p className="muted">Задайте вопрос об учёбе, стипендиях, проживании или академической мобильности. В ответе можно открыть подтверждающие фрагменты документов.</p>
          <div className="prompts">
            {prompts.map(({ label, teaser, question }) => <button type="button" key={label} onClick={() => submit(question)}>
              <span><strong>{label}</strong><span>{teaser}</span></span><Icon name="arrow" />
            </button>)}
          </div>
        </div> : <div className="messages" role="log" aria-label="История диалога">
          {chat.turns.map(turn => <div className="turn" key={turn.id}>
            <p className="user-message">{turn.question}</p>
            {turn.response && <Answer response={turn.response} onSelect={openSource} showDebug={Boolean(operatorToken)} />}
            {turn.phase === "failed" && <ErrorNotice error={turn.error}
              retry={!chat.waiting && turn === chat.turns.at(-1) ? () => { pinned.current = true; chat.retry(turn, inspect); } : undefined} />}
            {turn.phase === "waiting" && <div className="notice waiting" role="status">
              <span className="spinner" aria-hidden="true" /> Ожидаем ответ. Это может занять несколько секунд.
            </div>}
            {turn.phase === "cancelled" && <div className="notice" role="status">
              <p>Ожидание остановлено. Сервер ещё может обрабатывать вопрос.</p>
              {!chat.waiting && turn === chat.turns.at(-1) && <button type="button" onClick={() => chat.retry(turn, inspect)}>Повторить</button>}
            </div>}
          </div>)}
        </div>}
      </div>
      <form className="composer" onSubmit={event => { event.preventDefault(); submit(question); }}>
        <div className="compose-box">
          <label className="visually-hidden" htmlFor="question">Вопрос</label>
          <textarea id="question" ref={composer} rows={2} placeholder="Задайте вопрос об университете…" value={question}
            aria-invalid={size > QUESTION_LIMIT} aria-describedby="compose-help" onChange={event => setQuestion(event.target.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                if (!chat.waiting) event.currentTarget.form?.requestSubmit();
              }
            }} />
          {chat.waiting ? <button type="button" className="stop" onClick={event => {
            event.preventDefault();
            chat.stop();
          }}>Остановить ожидание</button>
            : <button type="submit" className="primary" disabled={!size || size > QUESTION_LIMIT}>Отправить <span aria-hidden="true">↑</span></button>}
        </div>
        <div className="compose-help" id="compose-help">
          <span>Enter — отправить · Shift+Enter — новая строка</span>
          {size > QUESTION_LIMIT && <span className="error-text" role="status">Максимум {QUESTION_LIMIT} символов</span>}
        </div>
      </form>
    </section>
    <SourceExplorer citations={citations} selected={selected} onSelect={openSource} onClose={closeSource} narrow={narrow} />
  </div>;
}
