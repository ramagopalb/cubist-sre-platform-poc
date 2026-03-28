"""
Reliability Monitor — SLO/SLA compliance tracking, error budget burn-rate alerting,
and multi-service health aggregation for high-frequency trading infrastructure.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class HealthStatus(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class BurnRateSeverity(str, Enum):
    NONE = "none"
    WARNING = "warning"
    CRITICAL = "critical"
    PAGE = "page"


@dataclass
class SLOConfig:
    """SLO configuration for a service."""
    service_name: str
    target: float          # e.g. 0.9997 = 99.97%
    window_days: int = 30

    def __post_init__(self) -> None:
        if not (0 < self.target < 1):
            raise ValueError(f"SLO target must be in (0, 1), got {self.target}")
        if self.window_days <= 0:
            raise ValueError("window_days must be positive")

    @property
    def error_budget_ratio(self) -> float:
        return 1.0 - self.target

    @property
    def error_budget_minutes(self) -> float:
        return self.window_days * 24 * 60 * self.error_budget_ratio

    def label(self) -> str:
        return f"{self.service_name}:{self.target:.4%}"


@dataclass
class ServiceMetrics:
    """Snapshot of service reliability metrics."""
    service_name: str
    total_requests: int
    failed_requests: int
    timestamp: float = field(default_factory=time.time)

    @property
    def success_rate(self) -> float:
        if self.total_requests == 0:
            return 1.0
        return 1.0 - self.failed_requests / self.total_requests

    @property
    def error_rate(self) -> float:
        return 1.0 - self.success_rate

    def is_empty(self) -> bool:
        return self.total_requests == 0


@dataclass
class BurnRateAlert:
    """Represents a burn-rate alert."""
    service_name: str
    burn_rate: float
    severity: BurnRateSeverity
    window_hours: int
    budget_consumed_pct: float

    def is_actionable(self) -> bool:
        return self.severity in (BurnRateSeverity.CRITICAL, BurnRateSeverity.PAGE)

    def summary(self) -> str:
        return (
            f"[{self.severity.value.upper()}] {self.service_name} "
            f"burn_rate={self.burn_rate:.2f}x over {self.window_hours}h window "
            f"({self.budget_consumed_pct:.1f}% budget consumed)"
        )


class ReliabilityMonitor:
    """
    Core reliability monitor for trading infrastructure.

    Tracks SLO compliance, computes error budget burn rates, and aggregates
    health status across multiple services.
    """

    # Burn-rate thresholds: (multiplier, window_hours, severity)
    BURN_RATE_RULES: List[tuple] = [
        (14.4, 1, BurnRateSeverity.PAGE),
        (6.0, 6, BurnRateSeverity.CRITICAL),
        (3.0, 24, BurnRateSeverity.WARNING),
        (1.0, 72, BurnRateSeverity.NONE),
    ]

    def __init__(self) -> None:
        self._slo_configs: Dict[str, SLOConfig] = {}
        self._metrics_history: Dict[str, List[ServiceMetrics]] = {}
        self._health_cache: Dict[str, HealthStatus] = {}

    # ── SLO Management ────────────────────────────────────────────────────────

    def register_slo(self, config: SLOConfig) -> None:
        self._slo_configs[config.service_name] = config
        if config.service_name not in self._metrics_history:
            self._metrics_history[config.service_name] = []

    def get_slo(self, service_name: str) -> Optional[SLOConfig]:
        return self._slo_configs.get(service_name)

    def list_services(self) -> List[str]:
        return list(self._slo_configs.keys())

    def remove_slo(self, service_name: str) -> bool:
        if service_name in self._slo_configs:
            del self._slo_configs[service_name]
            self._metrics_history.pop(service_name, None)
            self._health_cache.pop(service_name, None)
            return True
        return False

    # ── Metrics Ingestion ─────────────────────────────────────────────────────

    def record_metrics(self, metrics: ServiceMetrics) -> None:
        if metrics.service_name not in self._metrics_history:
            self._metrics_history[metrics.service_name] = []
        self._metrics_history[metrics.service_name].append(metrics)
        # invalidate cache
        self._health_cache.pop(metrics.service_name, None)

    def get_latest_metrics(self, service_name: str) -> Optional[ServiceMetrics]:
        history = self._metrics_history.get(service_name, [])
        return history[-1] if history else None

    def get_metrics_count(self, service_name: str) -> int:
        return len(self._metrics_history.get(service_name, []))

    # ── SLO Compliance ────────────────────────────────────────────────────────

    def is_slo_met(self, service_name: str) -> Optional[bool]:
        """Return True if the latest metrics snapshot meets the SLO."""
        config = self._slo_configs.get(service_name)
        metrics = self.get_latest_metrics(service_name)
        if config is None or metrics is None:
            return None
        return metrics.success_rate >= config.target

    def slo_compliance_pct(self, service_name: str) -> Optional[float]:
        """Return latest success rate as percentage."""
        metrics = self.get_latest_metrics(service_name)
        return metrics.success_rate * 100 if metrics else None

    def error_budget_consumed_pct(self, service_name: str) -> Optional[float]:
        """
        Return what percentage of the error budget has been consumed
        based on the latest metrics snapshot.
        """
        config = self._slo_configs.get(service_name)
        metrics = self.get_latest_metrics(service_name)
        if config is None or metrics is None:
            return None
        if config.error_budget_ratio == 0:
            return 100.0 if metrics.error_rate > 0 else 0.0
        return min(100.0, (metrics.error_rate / config.error_budget_ratio) * 100)

    def error_budget_remaining_pct(self, service_name: str) -> Optional[float]:
        consumed = self.error_budget_consumed_pct(service_name)
        return None if consumed is None else max(0.0, 100.0 - consumed)

    # ── Burn Rate ─────────────────────────────────────────────────────────────

    def compute_burn_rate(self, service_name: str) -> Optional[float]:
        """Burn rate = error_rate / error_budget_ratio."""
        config = self._slo_configs.get(service_name)
        metrics = self.get_latest_metrics(service_name)
        if config is None or metrics is None:
            return None
        if config.error_budget_ratio == 0:
            return float("inf") if metrics.error_rate > 0 else 0.0
        return metrics.error_rate / config.error_budget_ratio

    def evaluate_burn_rate_alerts(self, service_name: str) -> List[BurnRateAlert]:
        burn_rate = self.compute_burn_rate(service_name)
        budget_consumed = self.error_budget_consumed_pct(service_name)
        if burn_rate is None or budget_consumed is None:
            return []

        alerts: List[BurnRateAlert] = []
        for threshold, window_hours, severity in self.BURN_RATE_RULES:
            if burn_rate >= threshold:
                alerts.append(BurnRateAlert(
                    service_name=service_name,
                    burn_rate=burn_rate,
                    severity=severity,
                    window_hours=window_hours,
                    budget_consumed_pct=budget_consumed,
                ))
                break  # escalate to highest matching severity only
        return alerts

    # ── Health Status ─────────────────────────────────────────────────────────

    def compute_health(self, service_name: str) -> HealthStatus:
        if service_name in self._health_cache:
            return self._health_cache[service_name]

        config = self._slo_configs.get(service_name)
        metrics = self.get_latest_metrics(service_name)

        if config is None or metrics is None:
            return HealthStatus.UNKNOWN

        burn_rate = self.compute_burn_rate(service_name)
        if burn_rate is None:
            return HealthStatus.UNKNOWN

        if burn_rate >= 14.4:
            status = HealthStatus.CRITICAL
        elif burn_rate >= 3.0:
            status = HealthStatus.DEGRADED
        else:
            status = HealthStatus.HEALTHY

        self._health_cache[service_name] = status
        return status

    def aggregate_health(self) -> HealthStatus:
        """Return the worst health status across all monitored services."""
        if not self._slo_configs:
            return HealthStatus.UNKNOWN

        statuses = [self.compute_health(svc) for svc in self._slo_configs]
        priority = [HealthStatus.CRITICAL, HealthStatus.DEGRADED, HealthStatus.HEALTHY, HealthStatus.UNKNOWN]
        for p in priority:
            if p in statuses:
                return p
        return HealthStatus.UNKNOWN

    def health_summary(self) -> Dict[str, str]:
        return {svc: self.compute_health(svc).value for svc in self._slo_configs}

    # ── Reporting ─────────────────────────────────────────────────────────────

    def generate_report(self, service_name: str) -> Dict:
        config = self._slo_configs.get(service_name)
        metrics = self.get_latest_metrics(service_name)
        if config is None:
            return {"error": f"No SLO registered for {service_name}"}

        return {
            "service": service_name,
            "slo_target": config.target,
            "window_days": config.window_days,
            "error_budget_minutes": config.error_budget_minutes,
            "success_rate": metrics.success_rate if metrics else None,
            "slo_met": self.is_slo_met(service_name),
            "burn_rate": self.compute_burn_rate(service_name),
            "health": self.compute_health(service_name).value,
            "budget_consumed_pct": self.error_budget_consumed_pct(service_name),
            "budget_remaining_pct": self.error_budget_remaining_pct(service_name),
        }
