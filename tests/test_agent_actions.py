"""Unit tests for P7 Action Models, ActionType, ActionTarget, and Risk Classification."""
import json
import pytest

from core.agent_actions import AgentAction, ActionType, ActionTarget, RiskLevel, classify_risk
from core.screen_context import Element


def test_action_type_enum_and_aliases():
    assert ActionType.OPEN_APPLICATION.value == "OpenApplication"
    assert ActionType.OpenApplication.value == "OpenApplication"
    assert ActionType.DELETE_FILE.value == "DeleteFile"
    assert ActionType.DeleteFile.value == "DeleteFile"
    assert ActionType.CLICK_ELEMENT.value == "ClickElement"


def test_action_target_from_string():
    target = ActionTarget.from_str_or_target("Submit Button")
    assert target.semantic_name == "Submit Button"
    assert target.raw_reference == "Submit Button"
    assert target.to_str() == "Submit Button"


def test_action_target_from_dict():
    target = ActionTarget.from_str_or_target({"semantic_name": "Save", "automation_id": "btn_save"})
    assert target.semantic_name == "Save"
    assert target.automation_id == "btn_save"
    assert target.to_str() == "Save"


def test_agent_action_validation_and_risk():
    action = AgentAction(
        type=ActionType.CLICK_ELEMENT,
        target="Submit",
        arguments={"x": 10, "y": 20},
        reason="Test submission",
    )
    assert action.type == ActionType.CLICK_ELEMENT
    assert action.target_str == "Submit"
    assert action.risk_level is not None


def test_agent_action_is_retry_safe():
    safe_action = AgentAction(type=ActionType.READ_SCREEN)
    assert safe_action.is_retry_safe is True

    unsafe_delete = AgentAction(type=ActionType.DELETE_FILE, target="file.txt")
    assert unsafe_delete.is_retry_safe is False

    unsafe_cmd = AgentAction(type=ActionType.RUN_COMMAND, target="rm -rf /")
    assert unsafe_cmd.is_retry_safe is False


def test_risk_classification_rules():
    assert classify_risk(AgentAction(type=ActionType.RUN_COMMAND)) == RiskLevel.CRITICAL
    assert classify_risk(AgentAction(type=ActionType.DELETE_FILE)) == RiskLevel.HIGH
    assert classify_risk(AgentAction(type=ActionType.READ_SCREEN)) == RiskLevel.SAFE
    assert classify_risk(AgentAction(type=ActionType.CREATE_FOLDER)) == RiskLevel.LOW

    secret_elem = Element("1", "Password Input", "Edit", (0, 0, 10, 10), password=True)
    assert classify_risk(AgentAction(type=ActionType.TYPE_TEXT), secret_elem) == RiskLevel.CRITICAL


def test_action_serialization_roundtrip():
    action = AgentAction(type=ActionType.CREATE_FOLDER, target="my_folder")
    d = action.to_dict()
    assert d["type"] == "CreateFolder"
    assert d["target"] == "my_folder"
    assert d["risk"] == "LOW"

    restored = AgentAction.from_dict(d)
    assert restored.type == ActionType.CreateFolder
    assert restored.target_str == "my_folder"
