"""Approval gate. Write tools never execute when the model calls them: they become PendingActions.
Only UI/CLI code (a human clicking Approve / typing y) can call approve(). The LLM has no tool for it."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Callable


@dataclass
class PendingAction:
    id: str
    tool: str
    args: dict
    preview: str
    requested_by: str
    created_at: str
    status: str = "pending"       # pending | approved | rejected
    result: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class ApprovalQueue:
    def __init__(self) -> None:
        self._actions: dict[str, PendingAction] = {}
        self._counter = 0

    def propose(self, tool: str, args: dict, requested_by: str, preview: str) -> PendingAction:
        self._counter += 1
        action = PendingAction(id=f"A{self._counter}", tool=tool, args=dict(args), preview=preview,
                               requested_by=requested_by, created_at=datetime.now().isoformat(timespec="seconds"))
        self._actions[action.id] = action
        return action

    def get(self, action_id: str) -> PendingAction | None:
        return self._actions.get(action_id)

    def pending(self) -> list[PendingAction]:
        return [a for a in self._actions.values() if a.status == "pending"]

    def all(self) -> list[PendingAction]:
        return list(self._actions.values())

    def approve(self, action_id: str, executor: Callable[[PendingAction], str]) -> PendingAction:
        action = self._actions.get(action_id)
        if action is None or action.status != "pending":
            raise ValueError(f"No pending action {action_id}")
        action.result = executor(action)
        action.status = "approved"
        return action

    def reject(self, action_id: str) -> PendingAction:
        action = self._actions.get(action_id)
        if action is None or action.status != "pending":
            raise ValueError(f"No pending action {action_id}")
        action.status = "rejected"
        action.result = "rejected by user, nothing executed"
        return action
