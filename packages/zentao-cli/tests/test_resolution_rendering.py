from zentao_cli.modules.bugs.rendering import render_resolution, render_view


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
