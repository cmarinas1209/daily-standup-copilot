import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { BoardContext, activityKey } from "./board.js";
import { Avatar } from "./components/bits.jsx";
import Activity from "./components/Activity.jsx";
import Board from "./components/Board.jsx";
import CreateDialog from "./components/CreateDialog.jsx";
import Drawer from "./components/Drawer.jsx";

const POLL_MS = 2000;
const OVERLAY_MAX_WIDTH = 1280;   // matches the CSS breakpoint where the activity panel floats over the board
const isOverlay = () => window.innerWidth <= OVERLAY_MAX_WIDTH;

let toastSeq = 0;

export default function App() {
  const [data, setData] = useState(null);
  const [flash, setFlash] = useState({ ids: new Set(), gen: 0 });
  const [toasts, setToasts] = useState([]);
  const [live, setLive] = useState(true);
  const [filter, setFilter] = useState({ q: "", who: new Set(), mine: false });
  const [open, setOpenState] = useState(null);       // ticket id whose drawer is open
  const [shown, setShown] = useState(null);          // ticket the drawer displays (kept while it slides out)
  const [draft, setDraft] = useState("");
  const [activityOpen, setActivityState] = useState(false);
  const createRef = useRef(null);

  // Global listeners (poll, hashchange, Escape, click-outside) read these refs, so they always see the latest
  // values, including changes made earlier in the same event.
  const dataRef = useRef(null);
  const openRef = useRef(null);
  const activityRef = useRef(false);
  const setOpen = (id) => { openRef.current = id; setOpenState(id); };
  const setActivity = (v) => { activityRef.current = v; setActivityState(v); };

  const showToast = useCallback((a) => {
    const id = ++toastSeq;
    setToasts((ts) => [...ts, { id, a }]);
    setTimeout(() => setToasts((ts) => ts.filter((t) => t.id !== id)), 5000);
  }, []);

  const applyData = useCallback((d, { initial = false } = {}) => {
    const prev = dataRef.current;
    dataRef.current = d;
    const changed = new Set();
    if (prev) {
      for (const t of d.tickets) {
        const o = prev.tickets.find((x) => x.id === t.id);
        if (!o || o.status !== t.status || (o.comments || []).length !== (t.comments || []).length) changed.add(t.id);
      }
      if (!initial) {
        const seen = new Set(prev.activity.map(activityKey));
        d.activity.filter((a) => !seen.has(activityKey(a)) && a.source === "copilot").reverse().forEach(showToast);
      }
    }
    setData(d);
    setFlash((f) => ({ ids: changed, gen: f.gen + 1 }));
  }, [showToast]);

  const openTicket = useCallback((id) => {
    if (!dataRef.current?.tickets.some((t) => t.id === id)) return;
    if (openRef.current !== id) setDraft("");
    setOpen(id);
    setShown(id);
    if (location.hash !== "#" + id) history.replaceState(null, "", "#" + id);
  }, []);

  const closeDrawer = useCallback(() => {
    setOpen(null);
    history.replaceState(null, "", location.pathname);
  }, []);

  const mutate = useCallback(async (path, body) => {
    try { applyData(await api(path, body)); } catch (e) { alert(e.message); }
  }, [applyData]);

  // First load, deep link (#APP-104), then poll the cheap /api/version and refetch the board when it moves.
  // The activity panel starts closed; the Activity buttons open it.
  useEffect(() => {
    let timer;
    (async () => {
      applyData(await api("/api/board"), { initial: true });
      const id = location.hash.slice(1).toUpperCase();
      if (id) openTicket(id);
      timer = setInterval(async () => {
        try {
          const { version } = await api("/api/version");
          if (version !== dataRef.current.version) applyData(await api("/api/board"));
          setLive(true);
        } catch { setLive(false); }
      }, POLL_MS);
    })();
    return () => clearInterval(timer);
  }, [applyData, openTicket]);

  useEffect(() => {
    const onHash = () => { const id = location.hash.slice(1).toUpperCase(); if (id) openTicket(id); };
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (openRef.current) closeDrawer();
      else if (activityRef.current && isOverlay()) setActivity(false);
    };
    const onClick = (e) => {   // a click outside the floating activity panel closes it
      if (!activityRef.current || !isOverlay() || openRef.current) return;
      if (e.target.closest("#activity, #toggleActivity, #navActivity, .drawer, dialog")) return;
      setActivity(false);
    };
    window.addEventListener("hashchange", onHash);
    document.addEventListener("keydown", onKey);
    document.addEventListener("click", onClick);
    return () => {
      window.removeEventListener("hashchange", onHash);
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("click", onClick);
    };
  }, [openTicket, closeDrawer]);

  // The stylesheet keys the drawer and the activity panel off classes on <body>.
  useEffect(() => { document.body.classList.toggle("drawer-open", !!open); }, [open]);
  useEffect(() => { document.body.classList.toggle("hide-activity", !activityOpen); }, [activityOpen]);

  // The open ticket can disappear (e.g. "Reset demo data" removes tickets created during the demo).
  useEffect(() => {
    if (data && open && !data.tickets.some((t) => t.id === open)) closeDrawer();
  }, [data, open, closeDrawer]);

  if (!data) return null;

  const toggleActivity = () => setActivity(!activityRef.current);
  const toggleWho = (h) => setFilter((f) => {
    const who = new Set(f.who);
    who.has(h) ? who.delete(h) : who.add(h);
    return { ...f, who };
  });
  const enc = encodeURIComponent;
  const nowText = "Demo time: " + new Date(data.now).toLocaleString(undefined,
    { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

  return (
    <BoardContext.Provider value={data}>
      <div className="app">
        <nav className="sidebar">
          <div className="brand"><span className="brand-mark" />Ticketboard</div>
          <div className="project"><div className="project-icon">SF</div><div><b>{data.project}</b><small>Software project</small></div></div>
          <a className="nav-item active" href="#">▦ Board</a>
          <button className="nav-item" id="navActivity" onClick={toggleActivity}>↻ Activity</button>
          <div className="sidebar-foot">
            <span className={`live ${live ? "" : "off"}`}><span className="dot" /><span>{live ? "Live" : "Disconnected"}</span></span><br />
            Shared state with Standup Copilot<br /><span className="muted">{nowText}</span>
          </div>
        </nav>
        <div className="main">
          <header className="topbar">
            <div className="crumbs">Projects / <span>{data.project}</span></div>
            <h1>APP board</h1>
            <div className="toolbar">
              <label className="search">
                <input type="search" placeholder="Search board" aria-label="Search board"
                       onChange={(e) => { const q = e.target.value.trim(); setFilter((f) => ({ ...f, q })); }} />
              </label>
              <div className="avatars">
                {data.team.map((m) => {
                  const on = filter.who.has(m.handle);
                  return <button key={m.handle} className={on ? "on" : ""} aria-pressed={on} onClick={() => toggleWho(m.handle)}>
                    <Avatar handle={m.handle} lg /></button>;
                })}
              </div>
              <button className={`chip ${filter.mine ? "on" : ""}`} onClick={() => setFilter((f) => ({ ...f, mine: !f.mine }))}>Only my issues</button>
              <span className="spacer" />
              <button className="btn-primary" style={{ marginTop: 0 }} onClick={() => createRef.current.open()}>+ Create</button>
              <button className="chip" id="toggleActivity" onClick={toggleActivity}>Activity</button>
              <button className="chip" title="Restore the seed board for a fresh demo" onClick={() => {
                if (confirm("Reset the shared board to the seed data? Copilot and board edits are undone.")) mutate("/api/reset", {});
              }}>↺ Reset demo data</button>
            </div>
          </header>
          <div className="content">
            <Board filter={filter} flash={flash} onOpen={openTicket}
                   onMove={(id, status) => mutate(`/api/tickets/${enc(id)}/status`, { status })} />
            <Activity onClose={() => setActivity(false)} />
          </div>
        </div>
      </div>
      <div className="scrim" onClick={closeDrawer} />
      <Drawer
        ticketId={shown} onClose={closeDrawer} draft={draft} setDraft={setDraft}
        onStatus={(status) => mutate(`/api/tickets/${enc(open)}/status`, { status })}
        onComment={(text) => { setDraft(""); mutate(`/api/tickets/${enc(open)}/comments`, { text }); }}
      />
      <div className="toasts">
        {toasts.map(({ id, a }) => (
          <div className="toast" key={id}>🤖 <b>Standup Copilot</b> · approved by @{a.by}<br />{a.result}</div>
        ))}
      </div>
      <CreateDialog ref={createRef} onCreated={(d) => { applyData(d); openTicket(d.created); }} />
    </BoardContext.Provider>
  );
}
