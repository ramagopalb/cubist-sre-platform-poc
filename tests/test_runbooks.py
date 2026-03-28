"""Tests for runbook engine module — 28 tests."""
import pytest
from sre.runbooks import (
    RunbookStatus, StepResult, RunbookStep, RunbookExecution,
    Runbook, RunbookEngine,
    build_pod_crashloop_runbook, build_high_latency_runbook, build_slo_burn_runbook,
)
from datetime import datetime


# ── RunbookStep tests ─────────────────────────────────────────────────────────

class TestRunbookStep:
    def test_successful_step(self):
        step = RunbookStep("check", "desc", action=lambda: {"ok": True})
        result = step.execute()
        assert result["status"] == StepResult.SUCCESS.value

    def test_failing_step(self):
        def bad():
            raise RuntimeError("failure")
        step = RunbookStep("fail-step", "desc", action=bad)
        result = step.execute()
        assert result["status"] == StepResult.FAILURE.value

    def test_step_result_contains_elapsed(self):
        step = RunbookStep("t", "d", action=lambda: {})
        result = step.execute()
        assert "elapsed_seconds" in result

    def test_step_result_on_failure_propagated(self):
        def bad():
            raise ValueError("oops")
        step = RunbookStep("s", "d", action=bad, on_failure="abort")
        result = step.execute()
        assert result.get("on_failure") == "abort"

    def test_step_name_in_result(self):
        step = RunbookStep("my-step", "d", action=lambda: {})
        result = step.execute()
        assert result["step"] == "my-step"


# ── RunbookExecution tests ────────────────────────────────────────────────────

class TestRunbookExecution:
    def _exec(self):
        return RunbookExecution("test-rb", "TestAlert")

    def test_initial_status_not_started(self):
        assert self._exec().status == RunbookStatus.NOT_STARTED

    def test_success_count(self):
        ex = self._exec()
        ex.step_results = [{"status": "success"}, {"status": "success"}, {"status": "failure"}]
        assert ex.success_count == 2

    def test_failure_count(self):
        ex = self._exec()
        ex.step_results = [{"status": "failure"}]
        assert ex.failure_count == 1

    def test_duration_none_before_complete(self):
        assert self._exec().duration_seconds is None

    def test_duration_after_complete(self):
        ex = self._exec()
        ex.completed_at = datetime.utcnow()
        assert ex.duration_seconds is not None and ex.duration_seconds >= 0

    def test_to_summary_keys(self):
        ex = self._exec()
        ex.status = RunbookStatus.COMPLETED
        s = ex.to_summary()
        assert "runbook" in s and "status" in s and "escalated" in s


# ── Runbook tests ─────────────────────────────────────────────────────────────

class TestRunbook:
    def test_step_count_zero_initially(self):
        rb = Runbook("rb", "Alert")
        assert rb.step_count == 0

    def test_add_step_increments_count(self):
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d", action=lambda: {}))
        assert rb.step_count == 1

    def test_execute_success(self):
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d", action=lambda: {"ok": True}))
        ex = rb.execute()
        assert ex.status == RunbookStatus.COMPLETED

    def test_execute_abort_on_failure(self):
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d",
                                action=lambda: (_ for _ in ()).throw(RuntimeError("fail")),
                                on_failure="abort"))
        rb.add_step(RunbookStep("s2", "d", action=lambda: {}))
        ex = rb.execute()
        assert ex.status == RunbookStatus.FAILED

    def test_execute_escalate_on_failure(self):
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d",
                                action=lambda: (_ for _ in ()).throw(RuntimeError("fail")),
                                on_failure="escalate"))
        ex = rb.execute()
        assert ex.escalated

    def test_add_step_returns_runbook(self):
        rb = Runbook("rb", "Alert")
        result = rb.add_step(RunbookStep("s", "d", action=lambda: {}))
        assert result is rb


# ── RunbookEngine tests ───────────────────────────────────────────────────────

class TestRunbookEngine:
    def test_register_and_list(self):
        engine = RunbookEngine()
        rb = Runbook("rb", "MyAlert")
        engine.register(rb)
        assert "MyAlert" in engine.list_triggers()

    def test_get_runbook(self):
        engine = RunbookEngine()
        rb = Runbook("rb", "Alert")
        engine.register(rb)
        assert engine.get_runbook("Alert") is rb

    def test_trigger_nonexistent_returns_none(self):
        engine = RunbookEngine()
        assert engine.trigger("NonExistentAlert") is None

    def test_trigger_executes(self):
        engine = RunbookEngine()
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d", action=lambda: {}))
        engine.register(rb)
        ex = engine.trigger("Alert")
        assert ex is not None

    def test_execution_history_grows(self):
        engine = RunbookEngine()
        rb = Runbook("rb", "Alert")
        rb.add_step(RunbookStep("s", "d", action=lambda: {}))
        engine.register(rb)
        engine.trigger("Alert")
        engine.trigger("Alert")
        assert len(engine.get_execution_history()) == 2

    def test_success_rate_no_history(self):
        engine = RunbookEngine()
        assert engine.execution_success_rate() == 1.0


# ── Pre-built runbook factory tests ──────────────────────────────────────────

class TestBuiltInRunbooks:
    def test_crashloop_runbook_has_steps(self):
        rb = build_pod_crashloop_runbook()
        assert rb.step_count > 0

    def test_high_latency_runbook_trigger(self):
        rb = build_high_latency_runbook()
        assert rb.trigger_alert == "HighLatencyP99"

    def test_slo_burn_runbook_trigger(self):
        rb = build_slo_burn_runbook()
        assert rb.trigger_alert == "SLOBurnRateFast"

    def test_crashloop_runbook_executes(self):
        rb = build_pod_crashloop_runbook()
        ex = rb.execute()
        assert ex.status == RunbookStatus.COMPLETED

    def test_high_latency_runbook_executes(self):
        rb = build_high_latency_runbook()
        ex = rb.execute()
        assert ex.status == RunbookStatus.COMPLETED

    def test_slo_burn_runbook_executes(self):
        rb = build_slo_burn_runbook()
        ex = rb.execute()
        assert ex.status == RunbookStatus.COMPLETED
