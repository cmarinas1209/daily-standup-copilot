import { useState } from "react";
import { COLS, PRIO, useBoard, visible } from "../board.js";
import { Avatar, Label, TypeIcon } from "./bits.jsx";

function Badges({ t }) {
  const badges = [];
  const unfinished = t.dependencies.filter((d) => d.status !== "done");
  if (unfinished.length && t.status !== "done")
    badges.push(<span key="dep" className="badge red" title="Waiting on unfinished work">⛔ Blocked by {unfinished.map((d) => d.id).join(", ")}</span>);
  for (const p of t.linked_prs) {
    const k = `pr${p.number}`;
    if (p.state === "merged") badges.push(<span key={k} className="badge green">PR #{p.number} merged</span>);
    else if (p.ci_status === "failed") badges.push(<span key={k} className="badge red">PR #{p.number} · CI failed</span>);
    else if ((p.hours_waiting_for_review || 0) > 24) badges.push(<span key={k} className="badge amber">PR #{p.number} · review {Math.round(p.hours_waiting_for_review)}h</span>);
    else badges.push(<span key={k} className="badge grey">PR #{p.number} · {p.state}</span>);
  }
  if (t.stale) badges.push(<span key="stale" className="badge amber">⏱ {Math.round(t.days_since_update)}d no update</span>);
  return badges.length ? <div className="badges">{badges}</div> : null;
}

function Card({ t, flash, dragging, onOpen, onDragStart, onDragEnd }) {
  return (
    <article
      className={`card ${flash ? "flash" : ""} ${dragging ? "dragging" : ""}`}
      draggable="true" tabIndex={0} aria-label={`${t.id} ${t.title}`}
      onClick={() => onOpen(t.id)}
      onKeyDown={(e) => e.key === "Enter" && onOpen(t.id)}
      onDragStart={(e) => { e.dataTransfer.setData("text/plain", t.id); onDragStart(t.id); }}
      onDragEnd={onDragEnd}
    >
      <div className="card-title">{t.title}</div>
      {t.labels?.length ? <div className="labels">{t.labels.map((l) => <Label key={l}>{l}</Label>)}</div> : null}
      <Badges t={t} />
      <div className="card-foot">
        <TypeIcon ticket={t} />
        <span className={`key ${t.status === "done" ? "done" : ""}`}>{t.id}</span>
        <span className={`prio ${t.priority}`} title={`${t.priority} priority`}>{PRIO[t.priority] || ""}</span>
        <span className="spacer" />
        <Avatar handle={t.assignee} />
      </div>
    </article>
  );
}

// flash = { ids, gen }: cards whose status or comment count changed in the latest update. gen goes into the
// key so a card that changes again remounts and replays the highlight animation.
export default function Board({ filter, flash, onOpen, onMove }) {
  const data = useBoard();
  const [over, setOver] = useState(null);
  const [dragging, setDragging] = useState(null);

  return (
    <section className="board" id="board" aria-label="Board">
      {COLS.map(([st, label]) => {
        const items = data.tickets.filter((t) => t.status === st && visible(t, filter, data.me));
        return (
          <div
            key={st} className={`column ${over === st ? "over" : ""}`}
            onDragOver={(e) => { e.preventDefault(); if (over !== st) setOver(st); }}
            onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver((o) => (o === st ? null : o)); }}
            onDrop={(e) => {
              e.preventDefault();
              setOver(null);
              setDragging(null);   // the card may remount in its new column, so its dragend never reaches us
              const id = e.dataTransfer.getData("text/plain");
              const t = data.tickets.find((x) => x.id === id);
              if (t && t.status !== st) onMove(id, st);
            }}
          >
            <div className="col-head">{label} <span className="col-count">{items.length}</span></div>
            <div className="cards">
              {items.length ? items.map((t) => {
                const f = flash.ids.has(t.id);
                return (
                  <Card
                    key={f ? `${t.id}:${flash.gen}` : t.id} t={t} flash={f} dragging={dragging === t.id}
                    onOpen={onOpen} onDragStart={setDragging} onDragEnd={() => setDragging(null)}
                  />
                );
              }) : <div className="empty">Drop issues here</div>}
            </div>
          </div>
        );
      })}
    </section>
  );
}
