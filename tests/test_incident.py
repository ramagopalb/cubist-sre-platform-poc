"""Tests for incident_manager.py — 35 tests."""
import time
import pytest
from sre.incident_manager import (
    EscalationPolicy,
    Incident,
    IncidentManager,
    IncidentStatus,
    RootCause,
    RunbookResult,
    Severity,
)


# ── Incident Dataclass ────────────────────────────────────────────────────────

class TestIncident:
    def _make(self, severity=Severity.P1):
        return Incident(service="order-svc", title="High error rate", severity=severity)

    def test_creation(self):
        inc = self._make()
        assert inc.service == "order-svc"

    def test_default_status_open(self):
        assert self._make().status == IncidentStatus.OPEN

    def test_id_generated(self):
        inc = self._make()
        assert len(inc.id) > 0

    def test_acknowledge(self):
        inc = self._make()
        inc.acknowledge()
        assert inc.status == IncidentStatus.ACKNOWLEDGED

    def test_acknowledge_sets_timestamp(self):
        inc = self._make()
        inc.acknowledge()
        assert inc.acknowledged_at is not None

    def test_start_work(self):
        inc = self._make()
        inc.start_work()
        assert inc.status == IncidentStatus.IN_PROGRESS

    def test_mitigate(self):
        inc = self._make()
        inc.mitigate()
        assert inc.status == IncidentStatus.MITIGATED

    def test_resolve(self):
        inc = self._make()
        inc.resolve(RootCause.INFRASTRUCTURE)
        assert inc.status == IncidentStatus.RESOLVED
        assert inc.root_cause == RootCause.INFRASTRUCTURE

    def test_time_to_acknowledge(self):
        inc = self._make()
        time.sleep(0.01)
        inc.acknowledge()
        assert inc.time_to_acknowledge is not None
        assert inc.time_to_acknowledge >= 0

    def test_time_to_resolve_none_if_unresolved(self):
        assert self._make().time_to_resolve is None

    def test_is_active_open(self):
        assert self._make().is_active is True

    def test_is_active_resolved(self):
        inc = self._make()
        inc.resolve()
        assert inc.is_active is False

    def test_escalate(self):
        inc = self._make()
        initial = inc.escalation_level
        result = inc.escalate()
        assert result is True
        assert inc.escalation_level == initial + 1

    def test_escalate_at_max(self):
        inc = self._make()
        inc.escalation_level = 4
        result = inc.escalate(max_level=4)
        assert result is False

    def test_summary_contains_service(self):
        assert "order-svc" in self._make().summary()

    def test_is_p1_or_p2_true(self):
        assert self._make(Severity.P1).is_p1_or_p2() is True
        assert self._make(Severity.P2).is_p1_or_p2() is True

    def test_is_p1_or_p2_false(self):
        assert self._make(Severity.P3).is_p1_or_p2() is False

    def test_timeline_entries_added(self):
        inc = self._make()
        inc.acknowledge()
        inc.resolve()
        assert len(inc.timeline) >= 2


# ── IncidentManager ───────────────────────────────────────────────────────────

class TestIncidentManager:
    def setup_method(self):
        self.mgr = IncidentManager()
        policy = EscalationPolicy(service="order-svc")
        self.mgr.register_policy(policy)

    def test_create_incident(self):
        inc = self.mgr.create_incident("order-svc", "High latency", Severity.P1)
        assert inc.service == "order-svc"
        assert inc.severity == Severity.P1

    def test_get_incident(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P2)
        retrieved = self.mgr.get_incident(inc.id)
        assert retrieved is inc

    def test_get_nonexistent(self):
        assert self.mgr.get_incident("nonexistent") is None

    def test_list_active_incidents(self):
        inc = self.mgr.create_incident("order-svc", "Active", Severity.P1)
        actives = self.mgr.list_active_incidents()
        assert inc in actives

    def test_active_count_decreases_on_resolve(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        before = self.mgr.active_incident_count()
        self.mgr.resolve_incident(inc.id, RootCause.APPLICATION)
        assert self.mgr.active_incident_count() == before - 1

    def test_resolve_incident(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        result = self.mgr.resolve_incident(inc.id, RootCause.CONFIGURATION)
        assert result is True
        assert inc.status == IncidentStatus.RESOLVED

    def test_resolve_nonexistent(self):
        assert self.mgr.resolve_incident("bad-id") is False

    def test_escalate_incident(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        lvl = inc.escalation_level
        self.mgr.escalate_incident(inc.id)
        assert inc.escalation_level == lvl + 1

    def test_list_by_service(self):
        self.mgr.create_incident("order-svc", "Test", Severity.P2)
        incidents = self.mgr.list_incidents_by_service("order-svc")
        assert len(incidents) >= 1

    def test_list_by_severity(self):
        self.mgr.create_incident("order-svc", "P1 test", Severity.P1)
        p1s = self.mgr.list_incidents_by_severity(Severity.P1)
        assert len(p1s) >= 1

    def test_execute_runbook_success(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        result = self.mgr.execute_runbook(inc.id, "auto-remediate")
        assert result.success is True
        assert result.steps_executed > 0

    def test_execute_runbook_invalid_incident(self):
        result = self.mgr.execute_runbook("bad-id", "some-runbook")
        assert result.success is False

    def test_runbook_result_completion_pct(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        result = self.mgr.execute_runbook(inc.id, "fix-runbook")
        assert result.completion_pct == pytest.approx(100.0)

    def test_runbook_executed_flag(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        self.mgr.execute_runbook(inc.id, "my-runbook")
        assert inc.runbook_executed is True

    def test_register_and_list_runbooks(self):
        self.mgr.register_runbook("order-svc", "restart-pod")
        books = self.mgr.list_runbooks("order-svc")
        assert "restart-pod" in books

    def test_mttr_with_resolved_incident(self):
        inc = self.mgr.create_incident("order-svc", "MTTR test", Severity.P1)
        self.mgr.resolve_incident(inc.id)
        mttr = self.mgr.mttr_seconds()
        assert mttr is not None and mttr >= 0

    def test_mtta_with_acknowledged_incident(self):
        inc = self.mgr.create_incident("order-svc", "MTTA test", Severity.P2)
        inc.acknowledge()
        mtta = self.mgr.mtta_seconds()
        assert mtta is not None and mtta >= 0

    def test_severity_distribution(self):
        self.mgr.create_incident("order-svc", "P1", Severity.P1)
        self.mgr.create_incident("order-svc", "P2", Severity.P2)
        dist = self.mgr.severity_distribution()
        assert "P1" in dist and "P2" in dist

    def test_root_cause_distribution(self):
        inc = self.mgr.create_incident("order-svc", "Test", Severity.P1)
        self.mgr.resolve_incident(inc.id, RootCause.INFRASTRUCTURE)
        dist = self.mgr.root_cause_distribution()
        assert RootCause.INFRASTRUCTURE.value in dist

    def test_post_mortem_keys(self):
        inc = self.mgr.create_incident("order-svc", "Big outage", Severity.P1)
        self.mgr.resolve_incident(inc.id, RootCause.HUMAN_ERROR)
        pm = self.mgr.generate_post_mortem(inc.id)
        for key in ("incident_id", "service", "title", "severity", "root_cause", "timeline"):
            assert key in pm

    def test_post_mortem_nonexistent(self):
        pm = self.mgr.generate_post_mortem("nonexistent")
        assert "error" in pm

    def test_incident_count_total(self):
        before = self.mgr.incident_count()
        self.mgr.create_incident("order-svc", "Test", Severity.P3)
        assert self.mgr.incident_count() == before + 1

    def test_incident_count_by_service(self):
        before = self.mgr.incident_count("order-svc")
        self.mgr.create_incident("order-svc", "Test", Severity.P3)
        assert self.mgr.incident_count("order-svc") == before + 1
