"""Reuse completed PR results when the merged source and check inputs match."""

from __future__ import annotations

import hashlib
import json
import secrets
from pathlib import Path
from typing import Any, NamedTuple

from specular import ci_init, update_workflow
from specular.ci_store import CIError, CIStore, git, read_json, write_json


def result_key(base: str, tree: str, configuration: str) -> str:
    return hashlib.sha256(json.dumps([base, tree, configuration]).encode()).hexdigest()


def matches_source(store: CIStore, checked: dict[str, Any], tree: str, configuration: str) -> bool:
    """Match the frozen, pre-instrumentation source, not just its original HEAD."""
    return (
        checked.get("verdict") in ("PASS", "WARNING", "FAIL")
        and checked.get("source_tree") == tree
        and checked.get("check_key") == configuration
        and checked.get("dirty") is False
        and git(store.path(checked["source"]), "rev-parse", f"{checked['snapshot_commit']}^{{tree}}") == tree
    )


def register_candidate(store: CIStore, token: str) -> None:
    candidate = store.snapshot(token)
    configuration = candidate.get("check_key")
    if not configuration or candidate.get("dirty") is not False:
        return
    directory = ci_init._directory(store.root, ".github-ci/candidates")
    key = result_key(candidate["previous"], candidate["source_tree"], configuration)
    write_json(directory / f"{key}.json", {"snapshot": token})


def candidate_for(store: CIStore, current: dict[str, Any], tree: str, configuration: str) -> dict[str, Any] | None:
    key = result_key(current["token"], tree, configuration)
    path = store.path(f".github-ci/candidates/{key}.json")
    if not path.exists():
        return None
    candidate = store.snapshot(read_json(path)["snapshot"])
    if (candidate.get("previous"), candidate.get("source_tree"), candidate.get("check_key")) != (
        current["token"],
        tree,
        configuration,
    ):
        raise CIError("candidate index does not match its immutable check inputs")
    if not matches_source(store, candidate, tree, configuration):
        return None
    return candidate


class MergedPr(NamedTuple):
    """The PR that a push merged, and the snapshot of its latest check if that check completed."""

    number: int
    snapshot: str | None


def inherit(
    store: CIStore,
    source: Path,
    commit: str,
    configuration: str | None,
    *,
    merged_pr: MergedPr | None = None,
) -> dict[str, Any] | None:
    """Caller holds the ordinary CI store lease; no Agent or TLC is launched.

    With merged_pr, only that PR's result can be inherited, and the merge of that PR is recorded even when the
    branch cannot reuse its result. Without it, a PR result is found by the merged tree alone.
    """
    if configuration is None:
        return None
    current = store.current()
    tree = git(source, "rev-parse", f"{commit}^{{tree}}")
    from_current = matches_source(store, current, tree, configuration)
    if from_current:
        candidate = current
    elif merged_pr is not None:
        checked = _merged_pr_state(store, merged_pr)
        if checked is None:
            return None
        found = _reusable_snapshot(store, checked, current, tree, configuration)
        if found is None:
            _record_merge_without_reuse(store, checked["revisions"], tree)
            return None
        candidate = found
    else:
        found = candidate_for(store, current, tree, configuration)
        if found is None:
            return None
        candidate = found
    git(source, "merge-base", "--is-ancestor", current["source_commit"], commit)
    if from_current and current["source_commit"] == commit:
        return {**current, "reuse_kind": "current"}
    revisions = candidate.get("revisions")
    if not from_current and revisions is not None and revisions["pr"] is not None:
        # The bug history keeps an unmerged PR's findings apart from the branch's until the merge is recorded.
        # Unless it lets the branch reuse the PR result, check the merged code.
        try:
            reusable = update_workflow.record_merge(store.root, update_workflow.Revisions(**revisions), tree)
        except CIError as error:
            print(f"Not reusing the PR result: {error}")
            return None
        if not reusable:
            print("Not reusing the PR result: the update workflow asks for a check of the merged code")
            return None
    destination = ci_init._directory(store.root, f"inheritances/{secrets.token_hex(16)}")
    inputs = {
        **candidate,
        "previous": current["token"],
        "artifact": str(source),
        "source_commit": commit,
        "checked_source_commit": candidate.get("checked_source_commit", candidate["source_commit"]),
        "evidence_run_id": candidate.get("evidence_run_id", candidate["run_id"]),
        "revisions": None,
    }
    store.publish(destination, Path(candidate["model_path"]), inputs)
    return {**store.current(), "reuse_kind": "current" if from_current else "candidate"}


def _merged_pr_state(store: CIStore, merged_pr: MergedPr) -> dict[str, Any] | None:
    """The record of the merged PR's latest check, if that check completed."""
    if merged_pr.snapshot is None:
        print(f"Not reusing a PR result: PR {merged_pr.number} has no complete check")
        return None
    # Read the record without its source copy: cleanup removes that of a check from an older model.
    state = read_json(store.path(merged_pr.snapshot) / "state.json")
    if (state.get("revisions") or {}).get("pr") != merged_pr.number:
        raise CIError(f"the latest check of PR {merged_pr.number} does not belong to it")
    return {**state, "token": merged_pr.snapshot}


def _reusable_snapshot(
    store: CIStore, checked: dict[str, Any], current: dict[str, Any], tree: str, configuration: str
) -> dict[str, Any] | None:
    """The PR check, if it covered the merged tree from the branch's current model with this configuration."""
    if checked.get("source_tree") != tree or checked.get("previous") != current["token"]:
        return None
    snapshot = store.snapshot(checked["token"])
    return snapshot if matches_source(store, snapshot, tree, configuration) else None


def _record_merge_without_reuse(store: CIStore, revisions: dict[str, Any], tree: str) -> None:
    """Record the merge of the PR when the branch cannot reuse its check, so the bugs it reported stay known.

    The bug history keeps the PR's reports, not its ignore decisions, until the branch checks the merged code.
    """
    pr = revisions["pr"]
    try:
        update_workflow.record_merge(
            store.root, update_workflow.Revisions(**revisions), tree, pr_revision=revisions["revision"]
        )
    except CIError as error:
        print(f"Cannot record the merge of PR {pr}: {error}")
        return
    print(f"Recorded the merge of PR {pr}; the bugs it reported stay known while the branch checks the merged code")
