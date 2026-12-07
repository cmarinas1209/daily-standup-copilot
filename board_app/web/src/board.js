import { createContext, useContext } from "react";

export const COLS = [["todo", "To Do"], ["in_progress", "In Progress"], ["in_review", "In Review"], ["blocked", "Blocked"], ["done", "Done"]];
export const STATUS_LABEL = Object.fromEntries(COLS);
export const PRIO = { high: "↑", medium: "=", low: "↓" };
const COLORS = ["#0055CC", "#5E4DB2", "#216E4E", "#A54800", "#AE2E24", "#206A83", "#943D73"];

// The latest /api/board payload, available to every component.
export const BoardContext = createContext(null);
export const useBoard = () => useContext(BoardContext);

export const member = (data, h) => data.team.find((m) => m.handle === h) || { handle: h, name: h || "Unassigned" };
export const avatarColor = (handle) => COLORS[[...handle].reduce((a, c) => a + c.charCodeAt(0), 0) % COLORS.length];
export const isBug = (t) => (t.labels || []).includes("bug");

// "Dec 3 (yesterday)", measured against the demo's fixed "now", not the wall clock.
export function fmtDate(iso, nowIso) {
  if (!iso) return "";
  const d = new Date(iso), now = new Date(nowIso);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  const days = Math.round((day(now) - day(d)) / 86400000);
  const label = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return `${label} (${days <= 0 ? "today" : days === 1 ? "yesterday" : days + "d ago"})`;
}

export function visible(t, filter, me) {
  if (filter.mine && t.assignee !== me) return false;
  if (filter.who.size && !filter.who.has(t.assignee)) return false;
  if (filter.q) {
    const q = filter.q.toLowerCase();
    if (![t.id, t.title, (t.labels || []).join(" ")].some((s) => s.toLowerCase().includes(q))) return false;
  }
  return true;
}

// Identity of an activity entry, used to spot new ones between polls.
export const activityKey = (a) => [a.at, a.tool, a.ticket, a.result].join("|");
