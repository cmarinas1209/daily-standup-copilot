"""CLI entry point.

  python cli.py standup                      # morning standup
  python cli.py ask "Explain APP-104"        # one question / request
  python cli.py chat                         # interactive session
Flags: --trace (print agent trace after each answer), --quiet (hide live log lines)
Pending write actions are shown after each turn and need an explicit 'y' to run.
"""
from __future__ import annotations

import argparse
import sys

from copilot.agents.supervisor import Supervisor


def review_pending(sup: Supervisor, interactive: bool) -> None:
    for a in sup.approvals.pending():
        print(f"\n⏸  {a.id} needs approval ({a.tool}, proposed by {a.requested_by}):\n    "
              + a.preview.replace("\n", "\n    "))
        if not interactive or not sys.stdin.isatty():
            print("   (non-interactive: left pending, not executed)")
            continue
        answer = input("   Approve? [y/N] ").strip().lower()
        print("   " + (sup.approve(a.id) if answer in {"y", "yes"} else sup.reject(a.id)))


def run_turn(sup: Supervisor, message: str, show_trace: bool, interactive: bool) -> None:
    result = sup.handle(message)
    print(f"\n── route: {result.route} ({result.route_method}) " + "─" * 40)
    print(result.text)
    if show_trace:
        print("\n── agent trace " + "─" * 50)
        for e in result.trace:
            print(f"  [{e['agent'].upper()}] {e['kind']}: {e['message']}")
    review_pending(sup, interactive)


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily Standup Copilot")
    parser.add_argument("--trace", action="store_true", help="print the agent trace after each answer")
    parser.add_argument("--quiet", action="store_true", help="don't stream log lines to stderr")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("standup", help="draft today's standup")
    ask = sub.add_parser("ask", help="ask one question or request one action")
    ask.add_argument("message", nargs="+")
    sub.add_parser("chat", help="interactive session")
    args = parser.parse_args()

    sup = Supervisor(console_logs=not args.quiet)
    mode = sup.settings.llm_label if sup.llm.enabled else "offline (no GEMINI_API_KEY / GROQ_API_KEY)"
    print(f"Standup Copilot · @{sup.settings.me} · {sup.settings.now:%a %Y-%m-%d} · {mode}")
    if sup.store.activity_warning:
        print("⚠ " + sup.store.activity_warning)

    if args.cmd == "standup":
        run_turn(sup, "Run my morning standup", args.trace, True)
    elif args.cmd == "ask":
        run_turn(sup, " ".join(args.message), args.trace, True)
    else:
        print("Type a message (or 'quit'). Try: standup · explain APP-104 · mark APP-106 as blocked")
        while True:
            try:
                msg = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if msg.lower() in {"quit", "exit", "q"}:
                break
            if msg:
                run_turn(sup, msg, args.trace, True)


if __name__ == "__main__":
    main()
