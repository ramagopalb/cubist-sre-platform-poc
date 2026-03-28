"""Tests for alerting module — 35 tests."""
import pytest
from sre.alerting import AlertRule, AlertSeverity, AlertState


class TestAlertRule:
    def setup_method(self):
        self.rule = AlertRule(
            name="HighErrorRate",
            expr='rate(errors_total[5m]) > 0.01',
            duration="5m",
            severity=AlertSeverity.CRITICAL,
            summary="High error rate",
            description="Error rate above threshold"
        )

    def test_alert_name(self):
        assert self.rule.name == "HighErrorRate"

    def test_alert_expr(self):
        assert "errors_total" in self.rule.expr

    def test_alert_severity(self):
        assert self.rule.severity == AlertSeverity.CRITICAL

    def test_alert_duration(self):
        assert self.rule.duration == "5m"

    def test_alert_summary(self):
        assert self.rule.summary == "High error rate"

    def test_to_prometheus_rule_has_alert(self):
        rule_dict = self.rule.to_prometheus_rule()
        assert "alert" in rule_dict

    def test_to_prometheus_rule_name(self):
        rule_dict = self.rule.to_prometheus_rule()
        assert rule_dict["alert"] == "HighErrorRate"

    def test_to_prometheus_rule_has_expr(self):
        rule_dict = self.rule.to_prometheus_rule()
        assert "expr" in rule_dict

    def test_labels_default_empty(self):
        assert self.rule.labels == {}

    def test_annotations_default_empty(self):
        assert self.rule.annotations == {}

    def test_custom_labels(self):
        rule = AlertRule("test", "up==0", "1m", AlertSeverity.WARNING, "s", "d",
                         labels={"team": "sre"})
        assert rule.labels["team"] == "sre"

    def test_custom_annotations(self):
        rule = AlertRule("test", "up==0", "1m", AlertSeverity.WARNING, "s", "d",
                         annotations={"runbook": "https://wiki/runbook"})
        assert "runbook" in rule.annotations

    @pytest.mark.parametrize("severity", [AlertSeverity.INFO, AlertSeverity.WARNING,
                                           AlertSeverity.CRITICAL, AlertSeverity.PAGE])
    def test_all_severity_levels(self, severity):
        rule = AlertRule("test", "expr", "5m", severity, "sum", "desc")
        assert rule.severity == severity

    @pytest.mark.parametrize("duration", ["1m", "5m", "10m", "30m", "1h"])
    def test_various_durations(self, duration):
        rule = AlertRule("test", "expr", duration, AlertSeverity.WARNING, "s", "d")
        assert rule.duration == duration

    def test_alert_state_firing(self):
        assert AlertState.FIRING.value == "firing"

    def test_alert_state_resolved(self):
        assert AlertState.RESOLVED.value == "resolved"

    def test_alert_state_pending(self):
        assert AlertState.PENDING.value == "pending"

    def test_alert_state_inactive(self):
        assert AlertState.INACTIVE.value == "inactive"

    @pytest.mark.parametrize("name", ["CPUHigh", "MemoryLow", "DiskFull", "NetworkSaturated"])
    def test_various_alert_names(self, name):
        rule = AlertRule(name, "metric > 0.9", "5m", AlertSeverity.CRITICAL, "s", "d")
        assert rule.name == name

    def test_prometheus_rule_has_for(self):
        rule_dict = self.rule.to_prometheus_rule()
        assert "for" in rule_dict

    def test_prometheus_rule_for_value(self):
        rule_dict = self.rule.to_prometheus_rule()
        assert rule_dict["for"] == "5m"

    def test_description_set(self):
        assert self.rule.description == "Error rate above threshold"

    def test_severity_info_value(self):
        assert AlertSeverity.INFO.value == "info"

    @pytest.mark.parametrize("expr", ["up == 0", "rate(requests[5m]) > 100", "memory_bytes > 1e9"])
    def test_various_exprs(self, expr):
        rule = AlertRule("test", expr, "5m", AlertSeverity.WARNING, "s", "d")
        assert rule.expr == expr
