"""Write tools. These functions run ONLY from ApprovalQueue.approve(), after a human approves.
When the model calls a write tool, the registry queues it and returns PENDING_APPROVAL instead."""
from __future__ import annotations

from datetime import datetime

STATUSES = ["todo", "in_progress", "in_review", "blocked", "done"]


def preview(store, settings, tool: str, args: dict) -> str:
    me = settings.me
    if tool == "post_comment":
        t = store.tickets[args["ticket_id"]]
        return f'Comment on {t["id"]} ("{t["title"]}") as @{me}:\n"{args["text"]}"'
    if tool == "update_ticket_status":
        t = store.tickets[args["ticket_id"]]
        reason = f'\nReason: {args["reason"]}' if args.get("reason") else ""
        return f'Change {t["id"]} ("{t["title"]}") status: {t["status"]} -> {args["status"]}{reason}'
    if tool == "ping_teammate":
        about = f' about {args["ticket_id"]}' if args.get("ticket_id") else ""
        return f'Direct message to @{args["teammate"]}{about} from @{me}:\n"{args["message"]}"'
    return f"{tool}({args})"


def execute(store, settings, tool: str, args: dict) -> str:
    me = settings.me
    if tool == "post_comment":
        store.add_comment(args["ticket_id"], me, args["text"])
        result = f'Comment posted on {args["ticket_id"]}.'
    elif tool == "update_ticket_status":
        old = store.set_status(args["ticket_id"], args["status"])
        if args.get("reason"):
            store.add_comment(args["ticket_id"], me, f'Status {old} -> {args["status"]}: {args["reason"]}')
        result = f'{args["ticket_id"]} status changed {old} -> {args["status"]}.'
    elif tool == "ping_teammate":
        result = f'Message delivered to @{args["teammate"]} (mock outbox).'
    else:
        raise ValueError(f"Unknown write tool {tool}")
    store.append_audit({"at": datetime.now().isoformat(timespec="seconds"), "by": me, "source": "copilot",
                        "tool": tool, "ticket": args.get("ticket_id"), "args": args, "result": result,
                        "approved": True})
    return result
