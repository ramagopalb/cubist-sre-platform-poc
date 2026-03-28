"""
Prometheus alerting rule management and alert routing.
Implements SLO burn-rate rules and infrastructure health alerts.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from enum import Enum
import yaml


class AlertSeverity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    PAGE = "page"


class AlertState(Enum):
    INACTIVE = "inactive"
    PENDING = "pending"
    FIRING = "firing"
    RESOLVED = "resolved"


@dataclass
class AlertRule:
    """A Prometheus-style alert rule."""
    name: str
    expr: str
    duration: str  # e.g. "5m"
    severity: AlertSeverity
    summary: str
    description: str
    labels: Dict[str, str] = field(default_factory=dict)
    annotations: Dict[str, str] = field(default_factory=dict)

    def to_prometheus_rule(self) -> Dict:
        return {
            "alert": self.name,
            "expr": self.expr,
            "for": self.duration,
            "labels": {
                "severity": self.severity.value,
                **self.labels
            },
            "annotations": {
                "summary": self.summary,
                "description": self.description,
                **self.annotations
            }
        }

    def is_valid(self) -> bool:
        return bool(self.name and self.expr and self.duration and self.summary)


@dataclass
class AlertGroup:
    """A group of related alert rules."""
    name: str
    interval: str = "1m"
    rules: List[AlertRule] = field(default_factory=list)

    def add_rule(self, rule: AlertRule) -> None:
        self.rules.append(rule)

    def to_prometheus_groups(self) -> Dict:
        return {
            "name": self.name,
            "interval": self.interval,
            "rules": [r.to_prometheus_rule() for r in self.rules]
        }

    @property
    def rule_count(self) -> int:
        return len(self.rules)


@dataclass
class FiredAlert:
    """Represents a currently firing alert."""
    rule_name: str
    severity: AlertSeverity
    state: AlertState
    labels: Dict[str, str]
    annotations: Dict[str, str]
    started_at: str
    value: float = 0.0

    @property
    def is_actionable(self) -> bool:
        return self.state == AlertState.FIRING and self.severity in (
            AlertSeverity.CRITICAL, AlertSeverity.PAGE
        )

    def to_dict(self) -> Dict:
        return {
            "name": self.rule_name,
            "severity": self.severity.value,
            "state": self.state.value,
            "labels": self.labels,
            "annotations": self.annotations,
            "started_at": self.started_at,
            "value": self.value,
        }


class AlertRuleBuilder:
    """Fluent builder for common SRE alert rule patterns."""

    @staticmethod
    def slo_burn_rate_fast(service: str, slo_target: float) -> AlertRule:
        error_rate = 1.0 - slo_target
        return AlertRule(
            name=f"SLOBurnRateFast_{service}",
            expr=(
                f"(rate(http_requests_failed_total{{service='{service}'}}[1h]) "
                f"/ rate(http_requests_total{{service='{service}'}}[1h])) > {error_rate * 14.4:.6f}"
            ),
            duration="2m",
            severity=AlertSeverity.CRITICAL,
            summary=f"{service}: fast SLO burn rate detected",
            description=(
                f"Error rate for {service} is burning error budget at >14.4x the nominal rate. "
                f"At this rate, the 30-day error budget will be exhausted in ~2 hours."
            ),
            labels={"service": service, "slo_type": "availability"},
            annotations={"runbook": f"https://runbooks.internal/{service}/slo-burn-fast"}
        )

    @staticmethod
    def slo_burn_rate_slow(service: str, slo_target: float) -> AlertRule:
        error_rate = 1.0 - slo_target
        return AlertRule(
            name=f"SLOBurnRateSlow_{service}",
            expr=(
                f"(rate(http_requests_failed_total{{service='{service}'}}[6h]) "
                f"/ rate(http_requests_total{{service='{service}'}}[6h])) > {error_rate * 6.0:.6f}"
            ),
            duration="15m",
            severity=AlertSeverity.WARNING,
            summary=f"{service}: slow SLO burn rate detected",
            description=(
                f"Error rate for {service} is burning error budget at >6x the nominal rate "
                f"over a 6h window."
            ),
            labels={"service": service, "slo_type": "availability"},
            annotations={"runbook": f"https://runbooks.internal/{service}/slo-burn-slow"}
        )

    @staticmethod
    def pod_crash_looping(namespace: str = "default") -> AlertRule:
        return AlertRule(
            name="PodCrashLooping",
            expr=(
                f"increase(kube_pod_container_status_restarts_total{{namespace='{namespace}'}}[15m]) > 3"
            ),
            duration="5m",
            severity=AlertSeverity.CRITICAL,
            summary="Pod is crash-looping",
            description="Pod {{ $labels.pod }} in namespace {{ $labels.namespace }} has restarted more than 3 times in 15 minutes.",
            labels={"namespace": namespace, "team": "platform"},
        )

    @staticmethod
    def high_latency_p99(service: str, threshold_ms: float = 500.0) -> AlertRule:
        return AlertRule(
            name=f"HighLatencyP99_{service}",
            expr=(
                f"histogram_quantile(0.99, rate(http_request_duration_ms_bucket{{service='{service}'}}[5m])) "
                f"> {threshold_ms}"
            ),
            duration="5m",
            severity=AlertSeverity.WARNING,
            summary=f"{service}: p99 latency exceeds {threshold_ms}ms",
            description=f"The p99 request latency for {service} has exceeded {threshold_ms}ms for 5 minutes.",
            labels={"service": service, "metric": "latency"},
        )

    @staticmethod
    def node_memory_pressure(threshold_pct: float = 90.0) -> AlertRule:
        return AlertRule(
            name="NodeMemoryPressure",
            expr=(
                f"(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100 > {threshold_pct}"
            ),
            duration="10m",
            severity=AlertSeverity.WARNING,
            summary="Node memory utilisation above threshold",
            description=f"Node {{{{ $labels.instance }}}} memory utilisation exceeds {threshold_pct}%.",
            labels={"team": "platform"},
        )

    @staticmethod
    def error_budget_exhausted(service: str) -> AlertRule:
        return AlertRule(
            name=f"ErrorBudgetExhausted_{service}",
            expr=f"slo:error_budget_remaining{{service='{service}'}} <= 0",
            duration="0m",
            severity=AlertSeverity.PAGE,
            summary=f"{service}: error budget exhausted",
            description=f"The 30-day error budget for {service} has been fully exhausted. All further errors violate the SLO.",
            labels={"service": service, "escalation": "immediate"},
            annotations={"runbook": f"https://runbooks.internal/{service}/budget-exhausted"}
        )


class AlertRouter:
    """Routes fired alerts to appropriate notification channels."""

    def __init__(self):
        self._routes: Dict[str, List[str]] = {
            AlertSeverity.INFO.value: ["slack-general"],
            AlertSeverity.WARNING.value: ["slack-alerts", "email-oncall"],
            AlertSeverity.CRITICAL.value: ["slack-critical", "pagerduty-low"],
            AlertSeverity.PAGE.value: ["pagerduty-high", "slack-incidents"],
        }
        self._routing_log: List[Dict] = []

    def route_alert(self, alert: FiredAlert) -> List[str]:
        channels = self._routes.get(alert.severity.value, ["slack-general"])
        log_entry = {
            "alert": alert.rule_name,
            "severity": alert.severity.value,
            "channels": channels,
            "is_actionable": alert.is_actionable,
        }
        self._routing_log.append(log_entry)
        return channels

    def get_routing_log(self) -> List[Dict]:
        return list(self._routing_log)

    def update_route(self, severity: str, channels: List[str]) -> None:
        self._routes[severity] = channels

    def get_channels_for_severity(self, severity: AlertSeverity) -> List[str]:
        return self._routes.get(severity.value, [])

    def suppress_alerts(self, alert_names: List[str]) -> Dict[str, bool]:
        """Simulate alert suppression (maintenance window)."""
        return {name: True for name in alert_names}


class AlertRuleRegistry:
    """Central registry for all alert rule groups."""

    def __init__(self):
        self._groups: Dict[str, AlertGroup] = {}

    def add_group(self, group: AlertGroup) -> None:
        self._groups[group.name] = group

    def get_group(self, name: str) -> Optional[AlertGroup]:
        return self._groups.get(name)

    def list_groups(self) -> List[str]:
        return list(self._groups.keys())

    def total_rules(self) -> int:
        return sum(g.rule_count for g in self._groups.values())

    def find_rules_by_severity(self, severity: AlertSeverity) -> List[AlertRule]:
        rules = []
        for group in self._groups.values():
            rules.extend(r for r in group.rules if r.severity == severity)
        return rules

    def export_to_yaml(self) -> str:
        groups_data = [g.to_prometheus_groups() for g in self._groups.values()]
        return yaml.dump({"groups": groups_data}, default_flow_style=False, sort_keys=False)

    def validate_all_rules(self) -> Dict[str, List[str]]:
        invalid = {}
        for gname, group in self._groups.items():
            bad = [r.name for r in group.rules if not r.is_valid()]
            if bad:
                invalid[gname] = bad
        return invalid
