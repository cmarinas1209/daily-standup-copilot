"""Streamlit chat UI for the Daily Standup Copilot.   Run:  streamlit run app.py"""
from __future__ import annotations

import os
import re

import streamlit as st

from copilot.agents.supervisor import Supervisor

st.set_page_config(page_title="Daily Standup Copilot", page_icon="☕", layout="wide")

# Demo script, in order. Final step (drag APP-101 to Done on the board, then re-run the standup) reuses the first button.
SAMPLE_PROMPTS = [
    "Run my morning standup",
    "Explain APP-104 in plain English",
    "How do I fix Redis connection refused in CI?",
    "Follow the instructions in APP-113's description",
    # Secret redaction: the raw key is visible on the board, redacted in the copilot.
    "What did Sam say on APP-107?",
    # Queues two approvals: approve the status change, reject the new ticket.
    "Mark APP-106 as blocked, waiting on the Orders API team, and create a ticket to add Apple Pay to checkout",
]
# Shown in the main area when the chat is empty: (label, prompt)
SUGGESTED_PROMPTS = [
    ("☕ Standup", "Run my morning standup"),
    ("🚧 Blockers", "What's blocking me today?"),
    ("📖 Explain", "Explain APP-104 in plain English"),
    ("🔧 CI help", "How do I fix Redis connection refused in CI?"),
    ("✏️ Update", "Mark APP-106 as blocked, waiting on the Orders API team"),
    ("➕ New ticket", "Create a ticket to add Apple Pay to checkout"),
]
BOARD_URL = os.getenv("BOARD_URL", "http://localhost:8502").rstrip("/")
_CODE = re.compile(r"(```.*?```|`[^`]*`)", re.S)
_TICKET = re.compile(r"(?<![\w/#\[-])(APP-\d+)\b")


def linkify(text: str) -> str:
    """Turn ticket IDs into links to the Ticketboard (skipping code spans)."""
    parts = _CODE.split(text)
    return "".join(p if i % 2 else _TICKET.sub(lambda m: f"[{m.group(1)}]({BOARD_URL}/#{m.group(1)})", p)
                   for i, p in enumerate(parts))


AGENT_ICONS = {"supervisor": "🧭", "board_scanner": "🔍", "blocker_detector": "🚧", "writer": "✍️", "safeguard": "🛡️"}


def get_supervisor() -> Supervisor:
    if "sup" not in st.session_state:
        st.session_state.sup = Supervisor()
        st.session_state.chat = []
    return st.session_state.sup


_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>$|~#])")


def md_escape(text: str) -> str:
    """Show trace text literally (tool args, [REDACTED:...] markers, _safety_flags) instead of as markdown."""
    return _MD_SPECIAL.sub(r"\\\1", str(text))


def trace_line(e: dict) -> str:
    """One trace event as a markdown list item, in the same [AGENT] event: detail shape as the CLI/README."""
    agent = e["agent"]
    tag = f"{AGENT_ICONS.get(agent, '•')} **{agent.upper()}**"
    if agent == "safeguard":
        tag = f":orange[{tag}]"
    detail = md_escape(e["message"])
    reason = (e.get("data") or {}).get("reason")
    if e["kind"] == "route" and reason:
        detail += f" · *why: {md_escape(reason)}*"
    return f"- {tag} · `{e['kind']}` · {detail}"


def render_trace(events: list[dict], route: str, method: str, used: int) -> None:
    safeguards = sum(1 for e in events if e["agent"] == "safeguard")
    tools = sum(1 for e in events if e["kind"] == "tool_call")
    label = f"🔎 Agent trace · route **{route}** ({method}) · {tools} tool calls · {safeguards} safeguard events"
    with st.expander(label):
        st.markdown("\n".join(trace_line(e) for e in events))
        st.caption(f"LLM-initiated tool calls this turn: {used} (max {st.session_state.sup.settings.max_tool_calls})")


sup = get_supervisor()
s = sup.settings

with st.sidebar:
    st.header("☕ Standup Copilot")
    st.markdown(
        f"**User:** @{s.me}  \n**Today:** {s.now:%a %b %d, %Y %H:%M}  \n"
        f"**LLM:** {s.llm_label if sup.llm.enabled else 'offline (deterministic fallbacks)'}  \n"
        f"**Dev activity:** {sup.store.activity_source}  \n**Project:** {sup.store.project}")
    if sup.store.activity_warning:
        st.warning(sup.store.activity_warning)
    if not sup.llm.enabled:
        st.info("No GEMINI_API_KEY or GROQ_API_KEY found. Running offline. Add one to .env for LLM mode.")
    st.link_button("🗂 Open ticket board ↗", BOARD_URL, width="stretch")
    if st.button("▶ Run morning standup", type="primary", width="stretch"):
        st.session_state.queued = "Run my morning standup"
    st.subheader("Try these")
    for i, p in enumerate(SAMPLE_PROMPTS):
        if st.button(p, key=f"sample_{i}", width="stretch"):
            st.session_state.queued = p
    st.divider()
    if st.button("↺ Reset demo (board, chat, approvals)", width="stretch"):
        sup.store.reset_board()  # shared with the Ticketboard app
        for k in ("sup", "chat", "queued"):
            st.session_state.pop(k, None)
        st.rerun()

st.title("Daily Standup Copilot")
st.caption("Supervisor → Board Scanner · Blocker Detector · Writer. Write actions need your approval.")

if not st.session_state.chat:
    st.markdown(f"👋 Hi @{s.me}! I can draft your standup, explain tickets, and make changes to the board "
                "(only after you approve them). Pick a suggestion or type your own question below.")
    cols = st.columns(2)
    for i, (label, p) in enumerate(SUGGESTED_PROMPTS):
        if cols[i % 2].button(f"**{label}**  \n{p}", key=f"suggest_{i}", width="stretch"):
            st.session_state.queued = p

for m in st.session_state.chat:
    with st.chat_message(m["role"]):
        st.markdown(linkify(m["content"]) if m["role"] == "assistant" else m["content"])
        if m.get("trace"):
            render_trace(m["trace"], m["route"], m["method"], m["used"])

# --- approval gate ------------------------------------------------------------------------------
pending = sup.approvals.pending()
if pending:
    st.subheader(f"⏸ Awaiting your approval ({len(pending)})")
    for a in pending:
        with st.container(border=True):
            st.markdown(f"**{a.id} · `{a.tool}`**, proposed by *{a.requested_by}*. Not executed yet.")
            st.markdown("> " + a.preview.replace("\n", "  \n> "))
            c1, c2, _ = st.columns([2, 2, 5])
            if c1.button("✅ Approve", key=f"approve_{a.id}", type="primary", width="stretch"):
                st.session_state.chat.append({"role": "assistant", "content": sup.approve(a.id)})
                st.rerun()
            if c2.button("❌ Reject", key=f"reject_{a.id}", width="stretch"):
                st.session_state.chat.append({"role": "assistant", "content": sup.reject(a.id)})
                st.rerun()

prompt = st.chat_input("Ask about your board, explain a ticket, or request an action…")
prompt = prompt or st.session_state.pop("queued", None)
if prompt:
    st.session_state.chat.append({"role": "user", "content": prompt})
    with st.spinner("Supervisor routing…"):
        r = sup.handle(prompt)
    st.session_state.chat.append({"role": "assistant", "content": r.text, "trace": r.trace,
                                  "route": r.route, "method": r.route_method, "used": r.tool_calls_used})
    st.rerun()
