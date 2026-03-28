"""
Automated runbook engine for incident response.
Implements detection -> diagnosis -> remediation workflows.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Callable, Any
from enum import Enum
from datetime import datetime
import time


class RunbookStatus(Enum):
    NOT_STARTED = "not_started"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class StepResult(Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    SKIP = "skip"
    NEEDS_HUMAN = "needs_human"


@dataclass
class RunbookStep:
    """A single step in a runbook."""
    name: str
    description: str
    action: Callable[[], Dict[str, Any]]
    on_failure: str = "continue"  # "continue", "abort", "escalate"
    timeout_seconds: int = 30

    def execute(self) -> Dict[str, Any]:
        start = time.monotonic()
        try:
            result = self.action()
            elapsed = time.monotonic() - start
            return {
                "step": self.name,
                "status": StepResult.SUCCESS.value,
                "result": result,
                "elapsed_seconds": round(elapsed, 3),
            }
        except Exception as e:
            elapsed = time.monotonic() - start
            return {
                "step": self.name,
                "status": StepResult.FAILURE.value,
                "error": str(e),
                "elapsed_seconds": round(elapsed, 3),
                "on_failure": self.on_failure,
            }


@dataclass
class RunbookExecution:
    """Records the execution of a runbook."""
    runbook_name: str
    trigger_alert: str
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    status: RunbookStatus = RunbookStatus.NOT_STARTED
    step_results: List[Dict] = field(default_factory=list)
    escalated: bool = False
    notes: List[str] = field(default_factory=list)

    @property
    def duration_seconds(self) -> Optional[float]:
        if self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None

    @property
    def success_count(self) -> int:
        return sum(1 for s in self.step_results if s.get("status") == StepResult.SUCCESS.value)

    @property
    def failure_count(self) -> int:
        return sum(1 for s in self.step_results if s.get("status") == StepResult.FAILURE.value)

    def to_summary(self) -> Dict:
        return {
            "runbook": self.runbook_name,
            "trigger": self.trigger_alert,
            "status": self.status.value,
            "steps_run": len(self.step_results),
            "steps_succeeded": self.success_count,
            "steps_failed": self.failure_count,
            "duration_seconds": self.duration_seconds,
            "escalated": self.escalated,
        }


class Runbook:
    """An automated incident response runbook."""

    def __init__(self, name: str, trigger_alert: str, description: str = ""):
        self.name = name
        self.trigger_alert = trigger_alert
        self.description = description
        self._steps: List[RunbookStep] = []

    def add_step(self, step: RunbookStep) -> "Runbook":
        self._steps.append(step)
        return self

    @property
    def step_count(self) -> int:
        return len(self._steps)

    def execute(self) -> RunbookExecution:
        execution = RunbookExecution(
            runbook_name=self.name,
            trigger_alert=self.trigger_alert
        )
        execution.status = RunbookStatus.RUNNING

        for step in self._steps:
            result = step.execute()
            execution.step_results.append(result)

            if result["status"] == StepResult.FAILURE.value:
                if step.on_failure == "abort":
                    execution.status = RunbookStatus.FAILED
                    execution.notes.append(f"Aborted at step: {step.name}")
                    break
                elif step.on_failure == "escalate":
                    execution.escalated = True
                    execution.notes.append(f"Escalated due to step failure: {step.name}")

        if execution.status != RunbookStatus.FAILED:
            execution.status = RunbookStatus.COMPLETED

        execution.completed_at = datetime.utcnow()
        return execution


class RunbookEngine:
    """Central engine for managing and executing runbooks."""

    def __init__(self):
        self._runbooks: Dict[str, Runbook] = {}
        self._execution_history: List[RunbookExecution] = []

    def register(self, runbook: Runbook) -> None:
        self._runbooks[runbook.trigger_alert] = runbook

    def get_runbook(self, trigger_alert: str) -> Optional[Runbook]:
        return self._runbooks.get(trigger_alert)

    def list_triggers(self) -> List[str]:
        return list(self._runbooks.keys())

    def trigger(self, alert_name: str, context: Optional[Dict] = None) -> Optional[RunbookExecution]:
        runbook = self._runbooks.get(alert_name)
        if not runbook:
            return None
        execution = runbook.execute()
        self._execution_history.append(execution)
        return execution

    def get_execution_history(self) -> List[RunbookExecution]:
        return list(self._execution_history)

    def get_recent_executions(self, count: int = 10) -> List[Dict]:
        return [e.to_summary() for e in self._execution_history[-count:]]

    def execution_success_rate(self) -> float:
        if not self._execution_history:
            return 1.0
        completed = [e for e in self._execution_history
                     if e.status == RunbookStatus.COMPLETED]
        return len(completed) / len(self._execution_history)


# ── Pre-built runbook factories ──────────────────────────────────────────────

def build_pod_crashloop_runbook() -> Runbook:
    """Runbook for PodCrashLooping alert."""
    rb = Runbook(
        name="pod-crashloop-remediation",
        trigger_alert="PodCrashLooping",
        description="Diagnose and remediate crash-looping pods."
    )
    rb.add_step(RunbookStep(
        name="capture-pod-logs",
        description="Capture recent logs from crash-looping pod",
        action=lambda: {"logs_captured": True, "lines": 100}
    ))
    rb.add_step(RunbookStep(
        name="describe-pod-events",
        description="Get pod events and describe output",
        action=lambda: {"events_captured": True, "oom_detected": False}
    ))
    rb.add_step(RunbookStep(
        name="check-resource-limits",
        description="Check if pod is OOMKilled or hitting CPU throttle",
        action=lambda: {"oom": False, "cpu_throttle_pct": 12.5}
    ))
    rb.add_step(RunbookStep(
        name="restart-pod",
        description="Delete pod to trigger clean restart",
        action=lambda: {"pod_deleted": True, "new_pod_scheduled": True}
    ))
    rb.add_step(RunbookStep(
        name="verify-recovery",
        description="Wait and verify pod reaches Running state",
        action=lambda: {"pod_running": True, "ready": True, "restarts": 0}
    ))
    return rb


def build_high_latency_runbook() -> Runbook:
    """Runbook for HighLatencyP99 alert."""
    rb = Runbook(
        name="high-latency-diagnosis",
        trigger_alert="HighLatencyP99",
        description="Diagnose high p99 latency and apply remediation."
    )
    rb.add_step(RunbookStep(
        name="check-service-saturation",
        description="Check CPU/memory saturation for affected service",
        action=lambda: {"cpu_pct": 72.0, "mem_pct": 68.0, "saturated": False}
    ))
    rb.add_step(RunbookStep(
        name="check-downstream-dependencies",
        description="Check latency of database and downstream services",
        action=lambda: {"db_latency_ms": 45.0, "cache_hit_rate": 0.94}
    ))
    rb.add_step(RunbookStep(
        name="check-gc-pressure",
        description="Check garbage collection pause times",
        action=lambda: {"gc_pause_ms": 12.0, "gc_frequency": "low"}
    ))
    rb.add_step(RunbookStep(
        name="scale-horizontally",
        description="Scale up replica count by 2 if saturation detected",
        action=lambda: {"replicas_before": 3, "replicas_after": 5, "scaled": True}
    ))
    return rb


def build_slo_burn_runbook() -> Runbook:
    """Runbook for SLO burn-rate alert."""
    rb = Runbook(
        name="slo-burn-rate-response",
        trigger_alert="SLOBurnRateFast",
        description="Respond to fast SLO burn-rate alert."
    )
    rb.add_step(RunbookStep(
        name="identify-error-sources",
        description="Query Loki for error patterns in last 15 minutes",
        action=lambda: {"top_error": "ConnectionRefused", "count": 847, "endpoint": "/api/orders"}
    ))
    rb.add_step(RunbookStep(
        name="check-recent-deployments",
        description="Check if recent deployment is correlated with error spike",
        action=lambda: {"recent_deploy": True, "deploy_age_minutes": 12, "service": "order-service"}
    ))
    rb.add_step(RunbookStep(
        name="initiate-rollback",
        description="Initiate rollback if deployment correlation found",
        action=lambda: {"rollback_initiated": True, "previous_version": "v1.4.2"},
        on_failure="escalate"
    ))
    rb.add_step(RunbookStep(
        name="notify-stakeholders",
        description="Send incident notification to Slack and email",
        action=lambda: {"slack_sent": True, "email_sent": True, "incident_id": "INC-2024-0042"}
    ))
    return rb
