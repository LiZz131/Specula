"""PR comments that ask for a check: which ones start it, and for whom."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from specular import ci_request, github_ci

REPOSITORY = "example/project"


@pytest.mark.parametrize(
    ("body", "line"),
    [
        ("/specular run", "/specular run"),
        ("  /specular run  \n", "/specular run"),
        ("/specular run\nThe lease change needs a check.", "/specular run"),
        ("/specular  run", "/specular  run"),
        ("/specular", "/specular"),
        ("/specular runs", "/specular runs"),
        ("/specularrun", None),
        ("Please /specular run", None),
        ("LGTM\n/specular run", None),
        ("", None),
    ],
)
def test_command_is_the_first_line(body: str, line: str | None) -> None:
    assert ci_request.command(body) == line


class FakeGitHub:
    def __init__(
        self,
        permission: Any = "write",
        *,
        mode: str | int = "manual",
        fork: bool = False,
        target: str = "main",
        state: str = "open",
        merged: bool = False,
    ) -> None:
        self.permission = permission
        self.state = state
        self.merged = merged
        self.target = target
        self.mode = mode
        self.fork = fork
        self.paths: list[str] = []

    def __call__(self, path: str, raw: bool) -> bytes:
        self.paths.append(path)
        if path.endswith("/permission"):
            if isinstance(self.permission, int):
                raise urllib.error.HTTPError(path, self.permission, "error", {}, io.BytesIO())  # type: ignore[arg-type]
            if self.permission == "not json":
                return b"<html>"
            return json.dumps({"permission": self.permission}).encode()
        if path.endswith("/pulls/7"):
            head = "other/project" if self.fork else REPOSITORY
            return json.dumps(
                {
                    "state": self.state,
                    "merged": self.merged,
                    "head": {"sha": "a" * 40, "repo": {"full_name": head}},
                    "base": {"ref": self.target},
                }
            ).encode()
        if "/contents/.specular/ci.yml?ref=main" in path:
            assert raw
            if isinstance(self.mode, int):
                raise urllib.error.HTTPError(path, self.mode, "error", {}, io.BytesIO())  # type: ignore[arg-type]
            return f"trigger:\n  mode: {self.mode}\n".encode()
        raise AssertionError(path)


def comment(body: str = "/specular run", *, action: str = "created", pr: bool = True) -> dict[str, Any]:
    issue: dict[str, Any] = {"number": 7}
    if pr:
        issue["pull_request"] = {"url": "https://api.github.com/repos/example/project/pulls/7"}
    return {"action": action, "issue": issue, "comment": {"body": body, "user": {"login": "dev"}}}


def test_a_writer_starts_a_check_of_the_pr_head() -> None:
    result = ci_request.authorize(comment(), REPOSITORY, "main", FakeGitHub())
    assert result == ci_request.Request("a" * 40, "main", "dev")


@pytest.mark.parametrize("permission", ["admin", "maintain", "write"])
def test_writer_permissions_count_as_write_access(permission: str) -> None:
    assert ci_request.has_write_access(FakeGitHub(permission), REPOSITORY, "dev")


@pytest.mark.parametrize("permission", ["triage", "read", "none", None, 404, 500, "not json"])
def test_anything_else_is_no_write_access(permission: Any) -> None:
    assert not ci_request.has_write_access(FakeGitHub(permission), REPOSITORY, "dev")


@pytest.mark.parametrize(
    ("payload", "github", "reason"),
    [
        (comment(action="edited"), FakeGitHub(), "not a new comment"),
        (comment(pr=False), FakeGitHub(), "not a PR comment"),
        (comment("LGTM"), FakeGitHub(), "not a /specular command"),
        (comment("/specular skip flaky"), FakeGitHub(), "unknown command: /specular skip flaky"),
        (comment("/specular  run"), FakeGitHub(), "unknown command: /specular  run"),
        (comment(), FakeGitHub(state="closed"), "PR 7 is closed"),
        (comment(), FakeGitHub(state="closed", merged=True), "PR 7 is merged"),
        (comment(), FakeGitHub(target="release"), "PR targets release, not main"),
        (comment(), FakeGitHub(mode=404), "manual commands are off"),
        (comment(), FakeGitHub("read"), "@dev has no write access"),
        (comment(), FakeGitHub(fork=True), "PRs from forks are not checked"),
        (comment(), FakeGitHub(mode="auto"), "manual commands are off"),
    ],
)
def test_refusals_name_the_reason(payload: dict[str, Any], github: FakeGitHub, reason: str) -> None:
    assert ci_request.authorize(payload, REPOSITORY, "main", github) == reason


def test_in_auto_mode_nobody_is_asked_for_write_access() -> None:
    github = FakeGitHub("read", mode="auto")
    assert ci_request.authorize(comment(), REPOSITORY, "main", github) == "manual commands are off"
    assert not any(path.endswith("/permission") for path in github.paths)


def test_an_unreadable_configuration_is_an_error() -> None:
    with pytest.raises(ValueError, match="cannot read .specular/ci.yml on main"):
        ci_request.authorize(comment(), REPOSITORY, "main", FakeGitHub(mode=500))


def test_authorize_hands_the_request_to_the_check_job(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    event, outputs, summary = tmp_path / "event.json", tmp_path / "outputs", tmp_path / "summary"
    event.write_text(json.dumps(comment()))
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(ci_request, "github_get", lambda token: FakeGitHub())
    assert github_ci.authorize_comment("issue_comment", event, "main") == 0
    assert outputs.read_text() == f"head={'a' * 40}\nbranch=main\nrequested_by=dev\n"
    assert not summary.exists()


def test_a_refused_comment_starts_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    event, outputs, summary = tmp_path / "event.json", tmp_path / "outputs", tmp_path / "summary"
    event.write_text(json.dumps(comment()))
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(ci_request, "github_get", lambda token: FakeGitHub("read"))
    assert github_ci.authorize_comment("issue_comment", event, "main") == 0
    assert not outputs.exists()
    assert "Not run: @dev has no write access" in summary.read_text()


def push(**changes: Any) -> dict[str, Any]:
    return {"ref": "refs/heads/main", "after": "b" * 40, "deleted": False, **changes}


def pulls(*entries: tuple[int, str | None, str]) -> ci_request.Get:
    """GitHub's closed PRs into main: (number, merged_at, merge commit) each."""
    answer = [
        {"number": number, "merged_at": merged, "merge_commit_sha": commit, "base": {"ref": "main"}}
        for number, merged, commit in entries
    ]

    def get(path: str, raw: bool) -> bytes:
        assert path == f"repos/{REPOSITORY}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100"
        return json.dumps(answer).encode()

    return get


MERGED = "2026-12-31T00:00:00Z"


def test_the_pr_whose_merge_is_the_pushed_commit_is_found() -> None:
    assert ci_request.merged_pr(push(), REPOSITORY, pulls((6, MERGED, "c" * 40), (7, MERGED, "b" * 40))) == 7


@pytest.mark.parametrize(
    "entries",
    [
        (),
        ((6, MERGED, "c" * 40),),
        # A PR closed without merging has a test merge commit too.
        ((7, None, "b" * 40),),
    ],
)
def test_without_a_pr_merged_as_the_pushed_commit_none_is_named(entries: tuple[Any, ...]) -> None:
    assert ci_request.merged_pr(push(), REPOSITORY, pulls(*entries)) == "no PR merged into main as bbbbbbbbbbbb"


def test_a_deleted_branch_or_a_tag_has_no_merged_pr() -> None:
    assert ci_request.merged_pr(push(deleted=True), REPOSITORY, pulls()) == "not a push to a branch"
    assert ci_request.merged_pr(push(ref="refs/tags/v1"), REPOSITORY, pulls()) == "not a push to a branch"


def test_find_merged_pr_hands_the_number_to_the_check_job(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    event, outputs, summary = tmp_path / "event.json", tmp_path / "outputs", tmp_path / "summary"
    event.write_text(json.dumps(push()))
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(ci_request, "github_get", lambda token: pulls((7, MERGED, "b" * 40)))
    assert github_ci.find_merged_pr("push", event) == 0
    assert outputs.read_text() == "merged_pr=7\n"
    assert not summary.exists()


def test_a_failed_lookup_fails_the_job_and_hands_over_no_number(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    event, outputs, summary = tmp_path / "event.json", tmp_path / "outputs", tmp_path / "summary"
    event.write_text(json.dumps(push()))
    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    def forbidden(path: str, raw: bool) -> bytes:
        raise urllib.error.HTTPError(path, 403, "Forbidden", {}, io.BytesIO())  # type: ignore[arg-type]

    monkeypatch.setattr(ci_request, "github_get", lambda token: forbidden)
    assert github_ci.find_merged_pr("push", event) == 1
    assert not outputs.exists()
    assert "Cannot find the merged PR: HTTP Error 403: Forbidden" in summary.read_text()
