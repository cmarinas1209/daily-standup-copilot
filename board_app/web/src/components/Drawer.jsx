import { PRIO, STATUS_LABEL, fmtDate, member, useBoard } from "../board.js";
import { Avatar, Label, Lozenge, TypeIcon } from "./bits.jsx";

function IssueRow({ id, title, assignee, status }) {
  return (
    <div className="row">
      <a href={`#${id}`}>{id}</a><span className="grow">{title}</span><Avatar handle={assignee} /><Lozenge status={status} />
    </div>
  );
}

function PrRow({ p }) {
  const ci = p.ci_status === "failed" ? <span className="badge red">CI failed</span>
    : p.ci_status === "passed" ? <span className="badge green">CI passed</span>
    : <span className="badge grey">CI {p.ci_status}</span>;
  const wait = p.hours_waiting_for_review != null
    ? <span className={`badge ${p.hours_waiting_for_review > 24 ? "amber" : "grey"}`}>
        waiting {Math.round(p.hours_waiting_for_review)}h for {p.reviewers.map((r) => "@" + r).join(", ")}
      </span>
    : null;
  return (
    <div className="row">
      <b>PR #{p.number}</b>
      <span className="grow">{p.title} <span className="muted">· {p.branch || ""}</span></span>
      {wait}{ci}
      <span className={`lozenge ${p.state === "merged" ? "lz-done" : "lz-in_progress"}`}>{p.state}</span>
    </div>
  );
}

function Body({ t, draft, setDraft, onStatus, onComment }) {
  const data = useBoard();
  const deps = t.dependencies;
  const blocks = t.blocks.map((id) => data.tickets.find((x) => x.id === id)).filter(Boolean);
  const comments = t.comments || [];
  const post = () => { const text = draft.trim(); if (text) onComment(text); };

  return (
    <div className="drawer-body">
      <h2>{t.title}</h2>
      <div className="dgrid">
        <div>
          <div className="dsec"><h4>Description</h4>
            <div className="desc">{t.description || <span className="muted">No description</span>}</div></div>
          {t.acceptance_criteria?.length ? (
            <div className="dsec"><h4>Acceptance criteria</h4>
              <ul className="ac">{t.acceptance_criteria.map((c, i) => <li key={i}>{c}</li>)}</ul></div>
          ) : null}
          {deps.length || blocks.length ? (
            <div className="dsec"><h4>Linked issues</h4>
              {deps.length ? <><div className="rel">is blocked by</div>{deps.map((d) => <IssueRow key={d.id} {...d} />)}</> : null}
              {blocks.length ? <><div className="rel">blocks</div>{blocks.map((b) => <IssueRow key={b.id} {...b} />)}</> : null}
            </div>
          ) : null}
          {t.linked_prs.length || t.code_areas?.length ? (
            <div className="dsec"><h4>Development</h4>
              {t.linked_prs.map((p) => <PrRow key={p.number} p={p} />)}
              {t.code_areas?.length ? <><div className="rel">Code areas</div>
                {t.code_areas.map((p, i) => <span key={p}>{i ? " " : ""}<span className="code">{p}</span></span>)}</> : null}
            </div>
          ) : null}
          <div className="dsec"><h4>Comments ({comments.length})</h4>
            <div className="composer"><Avatar handle={data.me} />
              <div style={{ flex: 1 }}>
                <textarea placeholder={`Add a comment as @${data.me}…`} maxLength={1000}
                          value={draft} onChange={(e) => setDraft(e.target.value)} />
                <button className="btn-primary" onClick={post}>Save</button>
              </div>
            </div>
            {comments.length ? comments.map((c, i) => (
              <div className="comment" key={i}><Avatar handle={c.author} />
                <div>
                  <div className="comment-meta"><b>{member(data, c.author).name}</b><span>{fmtDate(c.date, data.now)}</span></div>
                  <div className="comment-text">{c.text}</div>
                </div>
              </div>
            )) : <p className="muted">No comments yet.</p>}
          </div>
        </div>
        <div>
          <select className={`status-select lz-${t.status}`} aria-label="Status" value={t.status}
                  onChange={(e) => onStatus(e.target.value)}>
            {data.statuses.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
          <div className="details" style={{ marginTop: 14 }}><h4>Details</h4>
            <dl className="kv">
              <dt>Assignee</dt><dd><Avatar handle={t.assignee} /> {member(data, t.assignee).name}</dd>
              <dt>Priority</dt><dd><span className={`prio ${t.priority}`}>{PRIO[t.priority] || ""}</span> {t.priority}</dd>
              <dt>Labels</dt><dd>{t.labels?.length ? t.labels.map((l) => <Label key={l}>{l}</Label>) : "None"}</dd>
              <dt>Updated</dt><dd>{fmtDate(t.last_updated, data.now)}{t.stale ? <> <span className="badge amber">stale</span></> : null}</dd>
            </dl>
          </div>
        </div>
      </div>
    </div>
  );
}

// Always mounted so it can slide in and out; it keeps showing the last ticket while sliding out.
export default function Drawer({ ticketId, onClose, ...rest }) {
  const data = useBoard();
  const t = data.tickets.find((x) => x.id === ticketId);
  return (
    <aside className="drawer" role="dialog" aria-modal="true" aria-label="Issue details">
      {t ? <>
        <div className="drawer-head"><TypeIcon ticket={t} /><a href={`#${t.id}`}>{data.project} / {t.id}</a><span className="spacer" />
          <button className="icon-btn" aria-label="Close" onClick={onClose}>×</button></div>
        <Body t={t} {...rest} />
      </> : null}
    </aside>
  );
}
