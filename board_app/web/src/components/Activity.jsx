import { activityKey, useBoard } from "../board.js";

function Entry({ a }) {
  const src = a.tool === "reset" ? "reset" : a.source || "copilot";
  const icon = src === "copilot" ? "🤖" : src === "reset" ? "↺" : "✎";
  const time = a.at ? new Date(a.at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
  return (
    <div className="act">
      <span className={`act-icon ${src}`}>{icon}</span>
      <div>
        {src === "copilot"
          ? <><b>Standup Copilot</b> <span className="tag">approved by @{a.by}</span></>
          : <><b>@{a.by}</b> on the board</>}
        {a.ticket ? <> <a href={`#${a.ticket}`}>{a.ticket}</a></> : null}
        <br />{a.result}<small>{time}</small>
      </div>
    </div>
  );
}

export default function Activity({ onClose }) {
  const { activity } = useBoard();
  return (
    <aside className="activity" id="activity">
      <h3>Recent activity<button className="icon-btn" aria-label="Close activity" onClick={onClose}>×</button></h3>
      {activity.length
        ? activity.map((a, i) => <Entry key={`${activityKey(a)}#${i}`} a={a} />)
        : <p className="muted">No changes yet. Approve an action in the copilot or drag a card.</p>}
    </aside>
  );
}
