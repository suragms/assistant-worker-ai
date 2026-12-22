"""Unit tests for ActionVerifier and postcondition strategies."""
import pytest
from pathlib import Path

from core.agent_actions import AgentAction, ActionType, RiskLevel, ActionResult
from core.action_verifier import ActionVerifier, VerificationStrategy, VerificationResult
from core.screen_context import ScreenContext, Element


def test_verifier_filesystem_exists_and_missing(tmp_path):
    verifier = ActionVerifier()
    file_path = tmp_path / "test.txt"
    file_path.write_text("hello")

    # FILE_EXISTS
    action_create = AgentAction(type=ActionType.CREATE_FOLDER, target=str(tmp_path / "new_dir"))
    res1 = verifier.verify_action(action_create, None, None)
    assert res1.strategy == VerificationStrategy.FILE_EXISTS.value

    # FILE_MISSING on delete
    file_path.unlink()
    action_del = AgentAction(type=ActionType.DELETE_FILE, target=str(file_path))
    res2 = verifier.verify_action(action_del, None, None)
    assert res2.success is True
    assert res2.strategy == VerificationStrategy.FILE_MISSING.value


def test_verifier_element_presence():
    verifier = ActionVerifier()
    before = ScreenContext(context_id="c1", visible_elements=[])
    after = ScreenContext(context_id="c2", visible_elements=[Element("1", "Done Button", "Button", (0, 0, 10, 10))])

    action = AgentAction(type=ActionType.CLICK_ELEMENT, target="Submit", expected_result="Done Button", verification="element_present")
    res = verifier.verify_action(action, before, after)
    assert res.success is True
    assert res.strategy == VerificationStrategy.ELEMENT_APPEARED.value


def test_can_retry_safety_rules():
    verifier = ActionVerifier()

    # ReadScreen: safe to retry
    safe_action = AgentAction(type=ActionType.READ_SCREEN)
    assert verifier.can_retry(safe_action, attempt_count=0) is True
    assert verifier.can_retry(safe_action, attempt_count=1) is True
    assert verifier.can_retry(safe_action, attempt_count=2) is False  # Max 2 retries

    # DeleteFile: NEVER safe to auto retry
    delete_action = AgentAction(type=ActionType.DELETE_FILE, target="file.txt")
    assert verifier.can_retry(delete_action, attempt_count=0) is False
