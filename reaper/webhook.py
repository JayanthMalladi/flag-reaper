"""reaper.webhook — archive-on-merge: when a reap PR is merged, archive the
flag in Flagsmith and tag it `reaped`.

Ground truth (HERMES_BUILD.md Prompt C+D step 2):
  * primary path: GitHub "PR merged" webhook event (``handle_pr_event``) —
    usable when the demo repo has a public URL / webhook configured;
  * fallback path: ``flag-reaper sync`` polls ``gh pr list --state merged``
    and archives any reap-branch merge it has not processed yet
    (``plan_sync`` + :class:`ProcessedStore`) — needs no public URL, which is
    why it's the demo's default.

Both paths converge on :func:`archive_flag`: the flag is archived
(``PATCH is_archived=true``) and tagged ``reaped`` in Flagsmith. Humans
approve every change — the merge is the approval.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

__all__ = [
    "parse_reap_branch", "handle_pr_event", "plan_sync",
    "ProcessedStore", "archive_flag", "REAPED_TAG",
]

REAPED_TAG = "reaped"


# ------------------------------------------------------------------ event parsing

def parse_reap_branch(head_ref: Optional[str]) -> Optional[str]:
    """'reap/<seeded>' -> '<seeded>'; any other branch (or None) -> None."""
    if not head_ref or not isinstance(head_ref, str):
        return None
    prefix = "reap/"
    if not head_ref.startswith(prefix):
        return None
    seeded = head_ref[len(prefix):]
    return seeded or None


def handle_pr_event(event) -> Optional[dict]:
    """A GitHub pull_request event -> the reap work to do, or None.

    Only ``action == "closed"`` + ``pull_request.merged`` + a ``reap/`` head
    branch is actionable; everything else (opened, reopened, non-reap
    branches, garbage payloads) is ignored.
    """
    if not isinstance(event, dict):
        return None
    if event.get("action") != "closed":
        return None
    pr = event.get("pull_request")
    if not isinstance(pr, dict) or not pr.get("merged"):
        return None
    head = pr.get("head") or {}
    seeded = parse_reap_branch(head.get("ref"))
    if seeded is None:
        return None
    repo = (head.get("repo") or {}).get("full_name") or ""
    return {"seeded_name": seeded, "pr": pr.get("number"), "repo": repo}


def plan_sync(merged_prs: Iterable[dict],
              already_processed: Iterable[str] = ()) -> tuple:
    """Pick which merged PRs still need archiving (the ``flag-reaper sync``
    polling fallback).

    ``merged_prs`` rows are ``gh pr list --state merged --json
    number,headRefName,mergedAt`` entries. Only reap-branch merges are
    actionable; PR numbers already in ``already_processed`` are skipped.
    Returns ``(todo, skipped)`` where each entry keeps the original row.
    """
    done = {str(n) for n in already_processed}
    todo: List[dict] = []
    skipped: List[dict] = []
    for row in merged_prs:
        ref = row.get("headRefName") or ""
        if parse_reap_branch(ref) is None:
            continue  # human/CI PR — not a reap
        if str(row.get("number")) in done:
            skipped.append(row)
        else:
            todo.append(row)
    return todo, skipped


# ------------------------------------------------------------------ processed store

class ProcessedStore:
    """Remember which merged PRs have already been archived (JSON file).

    Lives at ``.flag_reaper/merged_prs.json`` (gitignored local state) so a
    re-run of ``flag-reaper sync`` never double-archives a flag.
    """

    def __init__(self, path):
        self.path = Path(path)
        self._data: Dict[str, str] = {}
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._data = {}

    def is_processed(self, pr_number) -> bool:
        return str(pr_number) in self._data

    def mark_processed(self, pr_number, seeded_name: str) -> None:
        self._data[str(pr_number)] = seeded_name

    def processed_numbers(self) -> set:
        return set(self._data.keys())

    def processed_names(self) -> set:
        return set(self._data.values())

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, indent=2, sort_keys=True),
                             encoding="utf-8")


# ------------------------------------------------------------------ the archive op

def archive_flag(client, seeded_name: str, tags: Sequence[str] = (REAPED_TAG,)) -> dict:
    """Archive ``seeded_name`` in Flagsmith and attach the ``reaped`` tag.

    Idempotent-safe: re-archiving an already-archived feature is a no-op
    state-wise. Returns ``{"feature_id", "archived", "tagged"}`` so the CLI
    can report what happened.
    """
    f = next((x for x in client.features() if x.name == seeded_name), None)
    if f is None:
        raise SystemExit(f"'{seeded_name}' not found in Flagsmith — nothing to archive")
    client.patch_feature(f.id, {"is_archived": True})
    tag_id = client.ensure_tag(REAPED_TAG)
    client.patch_feature(f.id, {"tags": [tag_id]})  # the API wants a LIST of tag ids
    return {"feature_id": f.id, "archived": True, "tagged": True}
