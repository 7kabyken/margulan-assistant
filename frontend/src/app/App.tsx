import { useCallback, useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { HealthStatus } from "../components/HealthStatus";
import { Icon } from "../components/Icons";
import { useChat } from "../features/chat/useChat";
import { AssistantPage } from "../pages/AssistantPage";
import { KnowledgePage } from "../pages/KnowledgePage";

export function App() {
  const [token, setToken] = useState("");
  const [healthRevision, setHealthRevision] = useState(0);
  const [menu, setMenu] = useState(false);
  const [chatRevision, setChatRevision] = useState(0);
  const chat = useChat(token);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  useEffect(() => { setMenu(false); }, [pathname]);
  const refreshHealth = useCallback(() => setHealthRevision(value => value + 1), []);

  function newChat() {
    chat.clear();
    setChatRevision(value => value + 1);
    setMenu(false);
    navigate("/");
  }

  return <div className="shell">
    <a href="#main" className="skip-link">К содержимому</a>
    <aside className="sidebar">
      <div className="side-top">
        <div className="brand"><span className="brand-mark"><Icon name="cap" /></span>
          <span>Margulan Assistant<small>Академический помощник</small></span>
        </div>
        <button type="button" className="mobile-menu icon-button" aria-label="Меню"
          aria-expanded={menu} aria-controls="side-navigation" onClick={() => setMenu(!menu)}><Icon name="menu" /></button>
      </div>
      <div id="side-navigation" className={"side-navigation" + (menu ? " expanded" : "")}>
        <button type="button" className="primary new-chat" onClick={newChat}><Icon name="plus" /> Новый диалог</button>
        <nav aria-label="Основная навигация">
          <NavLink to="/" end onClick={() => setMenu(false)}><Icon name="chat" /> Ассистент</NavLink>
          <NavLink to="/knowledge" onClick={() => setMenu(false)}><Icon name="books" /> База знаний</NavLink>
        </nav>
      </div>
      <p className="side-footer">Неофициальный хакатонный проект</p>
    </aside>
    <main id="main" className="main" tabIndex={-1}>
      <header className="topbar">
        <strong>{pathname === "/knowledge" ? "База знаний" : "Ассистент"}</strong>
        <HealthStatus revision={healthRevision} />
      </header>
      <Routes>
        <Route path="/" element={<AssistantPage key={chatRevision} chat={chat} focusComposer={chatRevision > 0}
          operatorToken={token} setOperatorToken={setToken} />} />
        <Route path="/knowledge" element={<KnowledgePage token={token} setToken={setToken} refreshHealth={refreshHealth} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </main>
  </div>;
}
