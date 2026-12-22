"""Unit tests for AgentSession, state machine, and Stop/Take Over controls."""
import pytest
import time

from core.agent_actions import AgentAction, ActionType
from core.agent_session import AgentSession, SessionStatus, TaskStep, AutomationOwnership, CancellationToken


def test_session_status_transitions_and_history():
    session = AgentSession(session_id="test_sess_01")
    assert session.status == SessionStatus.IDLE

    step1 = TaskStep(description="Open app", action=AgentAction(type=ActionType.READ_SCREEN))
    steps = [step1]

    history = session.execute_plan(steps)
    assert len(history) == 1
    assert history[0].status == "completed"
    assert session.status == SessionStatus.COMPLETED


def test_stop_cancels_active_session_immediately():
    session = AgentSession(session_id="test_sess_02")
    session.stop()

    assert session.cancellation_token.is_cancelled() is True
    assert session.status == SessionStatus.CANCELLED

    # Executing plan when cancelled throws or sets cancelled status
    step = TaskStep(description="Click something", action=AgentAction(type=ActionType.CLICK_ELEMENT, target="Btn"))
    history = session.execute_plan([step])
    assert session.status in (SessionStatus.CANCELLED, SessionStatus.FAILED)


def test_take_over_releases_ownership_and_sets_status():
    session_id = "test_sess_03"

    # Acquire ownership lock
    acquired = AutomationOwnership.acquire(session_id, timeout=1.0)
    assert acquired is True
    assert AutomationOwnership.is_owner(session_id) is True

    session = AgentSession(session_id=session_id)
    session.take_over()

    # Verify status changed and ownership was released
    assert session.status == SessionStatus.TAKEN_OVER
    assert AutomationOwnership.is_owner(session_id) is False


def test_wait_for_window_and_element_timeout():
    session = AgentSession(session_id="test_sess_04")
    # Timeout check without active screen context engine returns False quickly
    assert session.wait_for_window("NonExistentWindow", timeout=0.1) is False
    assert session.wait_for_element("NonExistentElement", timeout=0.1) is False
