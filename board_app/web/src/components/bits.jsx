import { STATUS_LABEL, avatarColor, isBug, member, useBoard } from "../board.js";

export function Avatar({ handle, lg }) {
  const data = useBoard();
  const cls = `avatar ${lg ? "lg" : ""}`;
  if (!handle) return <span className={cls} style={{ background: "#8590A2" }}>?</span>;
  const m = member(data, handle);
  const initials = m.name.split(" ").map((p) => p[0]).join("").slice(0, 2).toUpperCase();
  return <span className={cls} style={{ background: avatarColor(handle) }} title={`${m.name} (@${handle})`}>{initials}</span>;
}

export const Lozenge = ({ status }) => <span className={`lozenge lz-${status}`}>{STATUS_LABEL[status] || status}</span>;

export const TypeIcon = ({ ticket }) => (
  <span className={`type ${isBug(ticket) ? "bug" : ""}`} title={isBug(ticket) ? "Bug" : "Story"} />
);

export const Label = ({ children }) => <span className="label">{children}</span>;
