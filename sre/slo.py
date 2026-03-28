"""
SLO (Service Level Objective) and Error Budget management.
Implements multi-window burn-rate alerting as used in Google SRE handbook.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
import math


@dataclass
class SLODefinition:
    """Defines an SLO for a service."""
    service_name: str
    slo_target: float  # e.g. 0.9997 for 99.97%
    window_days: int = 30
    metric_name: str = "request_success_rate"

    @property
    def error_budget_ratio(self) -> float:
        return 1.0 - self.slo_target

    @property
    def error_budget_minutes(self) -> float:
        return self.window_days * 24 * 60 * self.error_budget_ratio

    def is_valid(self) -> bool:
        return 0 < self.slo_target < 1.0 and self.window_days > 0


@dataclass
class ErrorBudgetStatus:
    """Current error budget consumption state."""
    slo: SLODefinition
    consumed_minutes: float
    window_start: datetime
    window_end: datetime

    @property
    def remaining_minutes(self) -> float:
        return max(0.0, self.slo.error_budget_minutes - self.consumed_minutes)

    @property
    def consumed_ratio(self) -> float:
        if self.slo.error_budget_minutes == 0:
            return 1.0
        return self.consumed_minutes / self.slo.error_budget_minutes

    @property
    def remaining_ratio(self) -> float:
        return max(0.0, 1.0 - self.consumed_ratio)

    @property
    def is_exhausted(self) -> bool:
        return self.remaining_minutes <= 0

    @property
    def status_label(self) -> str:
        if self.consumed_ratio >= 1.0:
            return "EXHAUSTED"
        elif self.consumed_ratio >= 0.9:
            return "CRITICAL"
        elif self.consumed_ratio >= 0.5:
            return "WARNING"
        else:
            return "HEALTHY"


@dataclass
class BurnRateWindow:
    """A burn-rate measurement window."""
    window_hours: int
    burn_rate: float
    threshold: float

    @property
    def is_burning(self) -> bool:
        return self.burn_rate > self.threshold

    @property
    def alert_severity(self) -> str:
        if self.burn_rate >= self.threshold * 3:
            return "critical"
        elif self.burn_rate >= self.threshold:
            return "warning"
        return "none"


class SLOManager:
    """Manages SLO tracking and burn-rate alerting for multiple services."""

    # Multi-window burn-rate thresholds (burn multiplier, window hours)
    BURN_RATE_RULES: List[Tuple[float, int]] = [
        (14.4, 1),   # Fast burn: 14.4x for 1h window
        (6.0, 6),    # Medium burn: 6x for 6h window
        (3.0, 24),   # Slow burn: 3x for 24h window
        (1.0, 72),   # Baseline: 1x for 72h window
    ]

    def __init__(self):
        self._slos: Dict[str, SLODefinition] = {}
        self._error_events: Dict[str, List[Dict]] = {}

    def register_slo(self, slo: SLODefinition) -> None:
        if not slo.is_valid():
            raise ValueError(f"Invalid SLO definition for {slo.service_name}")
        self._slos[slo.service_name] = slo
        self._error_events[slo.service_name] = []

    def get_slo(self, service_name: str) -> Optional[SLODefinition]:
        return self._slos.get(service_name)

    def list_services(self) -> List[str]:
        return list(self._slos.keys())

    def record_error_event(self, service_name: str, duration_minutes: float,
                           timestamp: Optional[datetime] = None) -> None:
        if service_name not in self._slos:
            raise KeyError(f"Service {service_name} not registered")
        if duration_minutes < 0:
            raise ValueError("Duration cannot be negative")
        event = {
            "duration_minutes": duration_minutes,
            "timestamp": timestamp or datetime.utcnow()
        }
        self._error_events[service_name].append(event)

    def get_error_budget_status(self, service_name: str,
                                as_of: Optional[datetime] = None) -> ErrorBudgetStatus:
        if service_name not in self._slos:
            raise KeyError(f"Service {service_name} not registered")
        slo = self._slos[service_name]
        as_of = as_of or datetime.utcnow()
        window_start = as_of - timedelta(days=slo.window_days)
        consumed = sum(
            e["duration_minutes"]
            for e in self._error_events[service_name]
            if window_start <= e["timestamp"] <= as_of
        )
        return ErrorBudgetStatus(
            slo=slo,
            consumed_minutes=consumed,
            window_start=window_start,
            window_end=as_of
        )

    def calculate_burn_rate(self, service_name: str, window_hours: int,
                            as_of: Optional[datetime] = None) -> float:
        """Calculate burn rate as multiple of nominal rate."""
        if service_name not in self._slos:
            raise KeyError(f"Service {service_name} not registered")
        slo = self._slos[service_name]
        as_of = as_of or datetime.utcnow()
        window_start = as_of - timedelta(hours=window_hours)
        consumed = sum(
            e["duration_minutes"]
            for e in self._error_events[service_name]
            if window_start <= e["timestamp"] <= as_of
        )
        # Nominal rate: error budget distributed evenly over window
        nominal_minutes = slo.error_budget_minutes * (window_hours / (slo.window_days * 24))
        if nominal_minutes == 0:
            return 0.0
        return consumed / nominal_minutes

    def evaluate_burn_rate_alerts(self, service_name: str,
                                  as_of: Optional[datetime] = None) -> List[BurnRateWindow]:
        results = []
        for threshold, window_hours in self.BURN_RATE_RULES:
            burn_rate = self.calculate_burn_rate(service_name, window_hours, as_of)
            results.append(BurnRateWindow(
                window_hours=window_hours,
                burn_rate=burn_rate,
                threshold=threshold
            ))
        return results

    def get_active_alerts(self, service_name: str,
                          as_of: Optional[datetime] = None) -> List[BurnRateWindow]:
        return [
            w for w in self.evaluate_burn_rate_alerts(service_name, as_of)
            if w.is_burning
        ]

    def time_to_budget_exhaustion(self, service_name: str,
                                  as_of: Optional[datetime] = None) -> Optional[float]:
        """Estimate hours until error budget exhaustion at current burn rate."""
        burn_rate = self.calculate_burn_rate(service_name, 1, as_of)
        if burn_rate <= 0:
            return None  # Not burning
        slo = self._slos[service_name]
        status = self.get_error_budget_status(service_name, as_of)
        if status.is_exhausted:
            return 0.0
        # Hours remaining = remaining_minutes / (burn_rate * nominal_rate_per_hour)
        nominal_per_hour = slo.error_budget_minutes / (slo.window_days * 24)
        burn_per_hour = burn_rate * nominal_per_hour
        if burn_per_hour <= 0:
            return None
        return status.remaining_minutes / burn_per_hour

    def generate_slo_report(self, service_name: str) -> Dict:
        slo = self._slos.get(service_name)
        if not slo:
            return {"error": f"Service {service_name} not found"}
        status = self.get_error_budget_status(service_name)
        alerts = self.get_active_alerts(service_name)
        tte = self.time_to_budget_exhaustion(service_name)
        return {
            "service": service_name,
            "slo_target_pct": round(slo.slo_target * 100, 4),
            "error_budget_minutes_total": round(slo.error_budget_minutes, 2),
            "error_budget_consumed_minutes": round(status.consumed_minutes, 2),
            "error_budget_remaining_minutes": round(status.remaining_minutes, 2),
            "error_budget_consumed_pct": round(status.consumed_ratio * 100, 2),
            "status": status.status_label,
            "active_burn_rate_alerts": len(alerts),
            "hours_to_exhaustion": round(tte, 2) if tte is not None else None,
        }
