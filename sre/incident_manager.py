"""
Incident Manager — PagerDuty-style escalation workflows, runbook automation,
MTTR tracking, and post-incident analysis with root cause classification.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class Severity(str, Enum):
    P1 = "P1"   # Critical — immediate page
    P2 = "P2"   # High — page within 5 minutes
    P3 = "P3"   # Medium — notify within 30 minutes
    P4 = "P4"   # Low — next business day


class IncidentStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    POST_MORTEM = "post_mortem"


class RootCause(str, Enum):
    INFRASTRUCTURE = "infrastructure"
    APPLICATION = "application"
    DEPENDENCY = "dependency"
    CAPACITY = "capacity"
    CONFIGURATION = "configuration"
    UNKNOWN = "unknown"
    HUMAN_ERROR = "human_error"


class EscalationLevel(int, Enum):
    L1 = 1
    L2 = 2
    L3 = 3
    MANAGEMENT = 4


@dataclass
class EscalationPolicy:
    """Defines escalation rules for a service."""
    service: str
    # maps severity to initial escalation level
    severity_to_level: Dict[str, int] = field(default_factory=lambda: {
        "P1": 1, "P2": 1, "P3": 2, "P4": 3
    })
    # escalate after N minutes if not acknowledged
    escalate_after_minutes: int = 15
    max_level: int = 4

    def initial_level(self, severity: Severity) -> int:
        return self.severity_to_level.get(severity.value, 1)


@dataclass
class Incident:
    """Represents a production incident."""
    service: str
    title: str
    severity: Severity
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    status: IncidentStatus = IncidentStatus.OPEN
    created_at: float = field(default_factory=time.time)
    acknowledged_at: Optional[float] = None
    mitigated_at: Optional[float] = None
    resolved_at: Optional[float] = None
    root_cause: RootCause = RootCause.UNKNOWN
    escalation_level: int = 1
    runbook_executed: bool = False
    timeline: List[str] = field(default_factory=list)
    tags: Dict[str, str] = field(default_factory=dict)

    def acknowledge(self) -> None:
        if self.status == IncidentStatus.OPEN:
            self.status = IncidentStatus.ACKNOWLEDGED
            self.acknowledged_at = time.time()
            self.timeline.append(f"Acknowledged at {self.acknowledged_at:.0f}")

    def start_work(self) -> None:
        if self.status in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED):
            self.status = IncidentStatus.IN_PROGRESS
            self.timeline.append(f"Work started at {time.time():.0f}")

    def mitigate(self) -> None:
        self.status = IncidentStatus.MITIGATED
        self.mitigated_at = time.time()
        self.timeline.append(f"Mitigated at {self.mitigated_at:.0f}")

    def resolve(self, root_cause: RootCause = RootCause.UNKNOWN) -> None:
        self.status = IncidentStatus.RESOLVED
        self.resolved_at = time.time()
        self.root_cause = root_cause
        self.timeline.append(f"Resolved at {self.resolved_at:.0f}, root_cause={root_cause.value}")

    def escalate(self, max_level: int = 4) -> bool:
        if self.escalation_level < max_level:
            self.escalation_level += 1
            self.timeline.append(f"Escalated to L{self.escalation_level} at {time.time():.0f}")
            return True
        return False

    @property
    def time_to_acknowledge(self) -> Optional[float]:
        if self.acknowledged_at is None:
            return None
        return self.acknowledged_at - self.created_at

    @property
    def time_to_mitigate(self) -> Optional[float]:
        if self.mitigated_at is None:
            return None
        return self.mitigated_at - self.created_at

    @property
    def time_to_resolve(self) -> Optional[float]:
        if self.resolved_at is None:
            return None
        return self.resolved_at - self.created_at

    @property
    def is_active(self) -> bool:
        return self.status not in (IncidentStatus.RESOLVED, IncidentStatus.POST_MORTEM)

    def is_p1_or_p2(self) -> bool:
        return self.severity in (Severity.P1, Severity.P2)

    def summary(self) -> str:
        return (
            f"[{self.severity.value}] Incident {self.id} | {self.service} | "
            f"{self.status.value} | {self.title}"
        )


@dataclass
class RunbookResult:
    """Result of executing an automated runbook."""
    runbook_name: str
    success: bool
    steps_executed: int
    steps_total: int
    output: str
    duration_seconds: float

    @property
    def completion_pct(self) -> float:
        if self.steps_total == 0:
            return 100.0
        return self.steps_executed / self.steps_total * 100


class IncidentManager:
    """
    Manages the full incident lifecycle:
    - Incident creation and tracking
    - Escalation policy enforcement
    - Runbook automation
    - MTTR / MTTD tracking
    - Post-incident analysis
    """

    def __init__(self) -> None:
        self._incidents: Dict[str, Incident] = {}
        self._policies: Dict[str, EscalationPolicy] = {}
        self._runbook_registry: Dict[str, List[str]] = {}  # service -> list of runbook names

    # ── Policy Management ─────────────────────────────────────────────────────

    def register_policy(self, policy: EscalationPolicy) -> None:
        self._policies[policy.service] = policy

    def get_policy(self, service: str) -> Optional[EscalationPolicy]:
        return self._policies.get(service)

    def register_runbook(self, service: str, runbook_name: str) -> None:
        if service not in self._runbook_registry:
            self._runbook_registry[service] = []
        if runbook_name not in self._runbook_registry[service]:
            self._runbook_registry[service].append(runbook_name)

    def list_runbooks(self, service: str) -> List[str]:
        return list(self._runbook_registry.get(service, []))

    # ── Incident Lifecycle ────────────────────────────────────────────────────

    def create_incident(self, service: str, title: str, severity: Severity,
                        tags: Optional[Dict[str, str]] = None) -> Incident:
        policy = self._policies.get(service)
        initial_level = policy.initial_level(severity) if policy else 1

        incident = Incident(
            service=service,
            title=title,
            severity=severity,
            escalation_level=initial_level,
            tags=tags or {},
        )
        incident.timeline.append(f"Created at {incident.created_at:.0f}")
        self._incidents[incident.id] = incident
        return incident

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        return self._incidents.get(incident_id)

    def list_active_incidents(self) -> List[Incident]:
        return [i for i in self._incidents.values() if i.is_active]

    def list_incidents_by_service(self, service: str) -> List[Incident]:
        return [i for i in self._incidents.values() if i.service == service]

    def list_incidents_by_severity(self, severity: Severity) -> List[Incident]:
        return [i for i in self._incidents.values() if i.severity == severity]

    def resolve_incident(self, incident_id: str, root_cause: RootCause = RootCause.UNKNOWN) -> bool:
        incident = self._incidents.get(incident_id)
        if incident is None or not incident.is_active:
            return False
        incident.resolve(root_cause)
        return True

    def escalate_incident(self, incident_id: str) -> bool:
        incident = self._incidents.get(incident_id)
        if incident is None:
            return False
        policy = self._policies.get(incident.service)
        max_level = policy.max_level if policy else 4
        return incident.escalate(max_level)

    # ── Runbook Execution ─────────────────────────────────────────────────────

    def execute_runbook(self, incident_id: str, runbook_name: str) -> RunbookResult:
        """Simulate runbook execution (in production, would trigger automation)."""
        incident = self._incidents.get(incident_id)
        steps = ["diagnose", "isolate", "remediate", "verify", "notify"]
        start = time.time()

        if incident is None:
            return RunbookResult(
                runbook_name=runbook_name,
                success=False,
                steps_executed=0,
                steps_total=len(steps),
                output=f"Incident {incident_id} not found",
                duration_seconds=0.0,
            )

        # Simulate step execution
        executed = len(steps)
        output = f"Runbook {runbook_name} executed for incident {incident_id}: {' -> '.join(steps)}"
        incident.runbook_executed = True
        incident.timeline.append(f"Runbook '{runbook_name}' executed at {time.time():.0f}")

        return RunbookResult(
            runbook_name=runbook_name,
            success=True,
            steps_executed=executed,
            steps_total=len(steps),
            output=output,
            duration_seconds=time.time() - start,
        )

    # ── MTTR / MTTD Analytics ─────────────────────────────────────────────────

    def mttr_seconds(self, service: Optional[str] = None) -> Optional[float]:
        """Mean time to resolve across resolved incidents."""
        resolved = [
            i for i in self._incidents.values()
            if i.status == IncidentStatus.RESOLVED and i.time_to_resolve is not None
        ]
        if service:
            resolved = [i for i in resolved if i.service == service]
        if not resolved:
            return None
        return sum(i.time_to_resolve for i in resolved) / len(resolved)  # type: ignore[arg-type]

    def mtta_seconds(self, service: Optional[str] = None) -> Optional[float]:
        """Mean time to acknowledge."""
        acked = [
            i for i in self._incidents.values()
            if i.time_to_acknowledge is not None
        ]
        if service:
            acked = [i for i in acked if i.service == service]
        if not acked:
            return None
        return sum(i.time_to_acknowledge for i in acked) / len(acked)  # type: ignore[arg-type]

    def incident_count(self, service: Optional[str] = None) -> int:
        if service:
            return sum(1 for i in self._incidents.values() if i.service == service)
        return len(self._incidents)

    def active_incident_count(self) -> int:
        return len(self.list_active_incidents())

    # ── Post-Incident Analysis ────────────────────────────────────────────────

    def root_cause_distribution(self) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for incident in self._incidents.values():
            key = incident.root_cause.value
            dist[key] = dist.get(key, 0) + 1
        return dist

    def severity_distribution(self) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for incident in self._incidents.values():
            key = incident.severity.value
            dist[key] = dist.get(key, 0) + 1
        return dist

    def generate_post_mortem(self, incident_id: str) -> Dict:
        incident = self._incidents.get(incident_id)
        if incident is None:
            return {"error": f"Incident {incident_id} not found"}
        return {
            "incident_id": incident.id,
            "service": incident.service,
            "title": incident.title,
            "severity": incident.severity.value,
            "status": incident.status.value,
            "root_cause": incident.root_cause.value,
            "created_at": incident.created_at,
            "resolved_at": incident.resolved_at,
            "time_to_acknowledge_s": incident.time_to_acknowledge,
            "time_to_mitigate_s": incident.time_to_mitigate,
            "time_to_resolve_s": incident.time_to_resolve,
            "escalation_level_reached": incident.escalation_level,
            "runbook_executed": incident.runbook_executed,
            "timeline": incident.timeline,
            "tags": incident.tags,
        }
