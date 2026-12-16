from zentao_cli.modules.bugs.adapters.detail import RESOLUTION_LABELS
from zentao_cli.modules.bugs.models import BugAction
from zentao_cli.modules.bugs.rendering import render_resolution, render_view
from zentao_cli.modules.bugs.resolution_models import Resolution
from zentao_cli.rendering.bugs import _action


def test_resolution_labels_cover_every_enum_member() -> None:
    """A label table key must be exactly the vendor value of one enum member."""

    assert set(RESOLUTION_LABELS) == {resolution.value for resolution in Resolution}


def test_duplicate_resolution_is_labelled_and_rendered() -> None:
    """Regression: the table used to key "duplicated" while the wire value is "duplicate"."""

    assert RESOLUTION_LABELS[Resolution.DUPLICATE.value] == "重复 Bug"

    rendered = _action(
        BugAction(action="resolved", extra=Resolution.DUPLICATE.value, extra_text="")
    )
    assert "重复 Bug" in rendered
    assert "`duplicate`" in rendered


def test_frozen_resolution_is_reviewable_in_terminal(capsys):
    render_resolution(
        {
            "plan": {
                "operation_id": "operation-123",
                "intent": {"bug_id": 7},
                "plan": {"payload": {"resolution": "fixed", "comment": "修复完成"}},
            },
            "output": "plan.json",
        }
    )
    rendered = capsys.readouterr().out
    assert "#7" in rendered
    assert "fixed" in rendered
    assert "修复完成" in rendered
    assert "operation-123" in rendered
    assert "plan.json" in rendered


def test_timeline_prints_actor_comment_and_changes(capsys):
    render_view(
        {
            "id": 7,
            "title": "Bug",
            "actions": [
                {
                    "id": 91,
                    "actor": {"account": "alice", "name": "Alice"},
                    "date": "2026-09-04",
                    "action": "commented",
                    "comment_text": "需要复验",
                    "histories": [{"field": "status", "old": "active", "new": "resolved"}],
                }
            ],
        }
    )
    rendered = capsys.readouterr().out
    assert "需要复验" in rendered
    assert "Alice" in rendered
    assert "active" in rendered and "resolved" in rendered


def test_verified_resolution_shows_after_state(capsys):
    render_resolution(
        {
            "bug_id": 7,
            "verified": True,
            "operation_id": "op",
            "after": {"status": "resolved", "resolution": "fixed"},
        }
    )
    rendered = capsys.readouterr().out
    assert "resolved" in rendered
    assert "fixed" in rendered
