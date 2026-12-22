"""Benchmark script for measuring Phase 3 Action Loop execution latency."""
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.agent_actions import AgentAction, ActionType, ActionTarget, RiskLevel
from core.action_executor import ActionExecutor
from core.action_verifier import ActionVerifier
from core.agent_session import AgentSession, TaskStep, SessionStatus
from core.screen_context import ScreenContext, ScreenContextEngine, Element, ScreenScope


class BenchmarkScreenEngine:
    def __init__(self):
        self.scope = ScreenScope.WINDOW

    def observe(self, force=False):
        return ScreenContext(
            window_handle=1001,
            active_window_title="Benchmark App",
            active_process="benchmark.exe",
            visible_elements=[Element("btn1", "Submit", "Button", (10, 10, 50, 30))]
        )


def run_benchmarks():
    screen = BenchmarkScreenEngine()
    executor = ActionExecutor(screen)
    verifier = ActionVerifier()
    session = AgentSession(session_id="bench_session", screen=screen, executor=executor, verifier=verifier)

    # 1. Measure Action Construction & Risk Classification Latency
    action_times = []
    for _ in range(100):
        t0 = time.perf_counter()
        act = AgentAction(type=ActionType.CLICK_ELEMENT, target="Submit", expected_result="Submit")
        action_times.append((time.perf_counter() - t0) * 1000)

    # 2. Measure Execution Strategy Dispatch Latency
    exec_times = []
    for _ in range(100):
        t0 = time.perf_counter()
        res = executor.execute(AgentAction(type=ActionType.READ_SCREEN))
        exec_times.append((time.perf_counter() - t0) * 1000)

    # 3. Measure Verification Latency
    before_ctx = screen.observe()
    after_ctx = screen.observe()
    act = AgentAction(type=ActionType.CLICK_ELEMENT, target="Submit", expected_result="Submit", verification="element_present")
    ver_times = []
    for _ in range(100):
        t0 = time.perf_counter()
        v_res = verifier.verify_action(act, before_ctx, after_ctx)
        ver_times.append((time.perf_counter() - t0) * 1000)

    # 4. Measure Full Session Step Loop Latency
    step_times = []
    for _ in range(50):
        step = TaskStep(description="Test step", action=AgentAction(type=ActionType.READ_SCREEN))
        t0 = time.perf_counter()
        session.execute_step(step)
        step_times.append((time.perf_counter() - t0) * 1000)

    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "action_model_latency_ms": {
            "mean": sum(action_times) / len(action_times),
            "min": min(action_times),
            "max": max(action_times),
        },
        "executor_dispatch_latency_ms": {
            "mean": sum(exec_times) / len(exec_times),
            "min": min(exec_times),
            "max": max(exec_times),
        },
        "verifier_latency_ms": {
            "mean": sum(ver_times) / len(ver_times),
            "min": min(ver_times),
            "max": max(ver_times),
        },
        "session_step_loop_latency_ms": {
            "mean": sum(step_times) / len(step_times),
            "min": min(step_times),
            "max": max(step_times),
        }
    }

    report_dir = Path(__file__).resolve().parent.parent / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    out_file = report_dir / "phase3_actions_latency.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Benchmark report saved to {out_file}")
    return report


if __name__ == "__main__":
    run_benchmarks()
