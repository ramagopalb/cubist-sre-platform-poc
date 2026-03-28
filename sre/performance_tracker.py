"""
Performance Tracker — Low-latency infrastructure metrics (P50/P95/P99),
throughput analysis, and automated anomaly detection for trading-critical systems.
"""
from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


class AnomalyType(str, Enum):
    LATENCY_SPIKE = "latency_spike"
    THROUGHPUT_DROP = "throughput_drop"
    ERROR_SURGE = "error_surge"
    NONE = "none"


@dataclass
class LatencySample:
    """A single latency measurement in milliseconds."""
    service: str
    value_ms: float
    timestamp: float = field(default_factory=time.time)
    operation: str = "default"

    def __post_init__(self) -> None:
        if self.value_ms < 0:
            raise ValueError("Latency cannot be negative")


@dataclass
class ThroughputSample:
    """Requests-per-second measurement."""
    service: str
    rps: float
    timestamp: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        if self.rps < 0:
            raise ValueError("RPS cannot be negative")


@dataclass
class PerformanceAnomaly:
    service: str
    anomaly_type: AnomalyType
    observed_value: float
    threshold: float
    message: str

    def is_critical(self) -> bool:
        return self.anomaly_type in (AnomalyType.LATENCY_SPIKE, AnomalyType.ERROR_SURGE)


@dataclass
class LatencyThresholds:
    """SLA latency thresholds in milliseconds."""
    p50_ms: float = 5.0
    p95_ms: float = 20.0
    p99_ms: float = 50.0
    max_ms: float = 200.0

    def __post_init__(self) -> None:
        if not (self.p50_ms <= self.p95_ms <= self.p99_ms <= self.max_ms):
            raise ValueError("Thresholds must be monotonically increasing: p50 <= p95 <= p99 <= max")


class PerformanceTracker:
    """
    Tracks latency and throughput metrics for trading infrastructure.

    Provides percentile calculations, anomaly detection, and trend analysis
    suitable for high-frequency trading SLO enforcement.
    """

    def __init__(self) -> None:
        self._latency_samples: Dict[str, List[LatencySample]] = {}
        self._throughput_samples: Dict[str, List[ThroughputSample]] = {}
        self._thresholds: Dict[str, LatencyThresholds] = {}
        self._baseline_rps: Dict[str, float] = {}

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_thresholds(self, service: str, thresholds: LatencyThresholds) -> None:
        self._thresholds[service] = thresholds

    def set_baseline_rps(self, service: str, baseline: float) -> None:
        if baseline < 0:
            raise ValueError("Baseline RPS cannot be negative")
        self._baseline_rps[service] = baseline

    def get_thresholds(self, service: str) -> Optional[LatencyThresholds]:
        return self._thresholds.get(service)

    # ── Data Ingestion ────────────────────────────────────────────────────────

    def record_latency(self, sample: LatencySample) -> None:
        if sample.service not in self._latency_samples:
            self._latency_samples[sample.service] = []
        self._latency_samples[sample.service].append(sample)

    def record_throughput(self, sample: ThroughputSample) -> None:
        if sample.service not in self._throughput_samples:
            self._throughput_samples[sample.service] = []
        self._throughput_samples[sample.service].append(sample)

    def record_latencies_bulk(self, service: str, values_ms: List[float]) -> None:
        for v in values_ms:
            self.record_latency(LatencySample(service=service, value_ms=v))

    # ── Percentile Calculations ───────────────────────────────────────────────

    def _get_sorted_latencies(self, service: str) -> List[float]:
        samples = self._latency_samples.get(service, [])
        return sorted(s.value_ms for s in samples)

    def _percentile(self, sorted_data: List[float], pct: float) -> Optional[float]:
        if not sorted_data:
            return None
        if pct <= 0:
            return sorted_data[0]
        if pct >= 100:
            return sorted_data[-1]
        idx = (len(sorted_data) - 1) * pct / 100
        lower = int(idx)
        upper = lower + 1
        if upper >= len(sorted_data):
            return sorted_data[lower]
        frac = idx - lower
        return sorted_data[lower] * (1 - frac) + sorted_data[upper] * frac

    def p50(self, service: str) -> Optional[float]:
        return self._percentile(self._get_sorted_latencies(service), 50)

    def p95(self, service: str) -> Optional[float]:
        return self._percentile(self._get_sorted_latencies(service), 95)

    def p99(self, service: str) -> Optional[float]:
        return self._percentile(self._get_sorted_latencies(service), 99)

    def p999(self, service: str) -> Optional[float]:
        return self._percentile(self._get_sorted_latencies(service), 99.9)

    def max_latency(self, service: str) -> Optional[float]:
        samples = self._latency_samples.get(service, [])
        return max(s.value_ms for s in samples) if samples else None

    def min_latency(self, service: str) -> Optional[float]:
        samples = self._latency_samples.get(service, [])
        return min(s.value_ms for s in samples) if samples else None

    def mean_latency(self, service: str) -> Optional[float]:
        samples = self._latency_samples.get(service, [])
        if not samples:
            return None
        return statistics.mean(s.value_ms for s in samples)

    def stddev_latency(self, service: str) -> Optional[float]:
        values = [s.value_ms for s in self._latency_samples.get(service, [])]
        if len(values) < 2:
            return None
        return statistics.stdev(values)

    def sample_count(self, service: str) -> int:
        return len(self._latency_samples.get(service, []))

    # ── Throughput ────────────────────────────────────────────────────────────

    def latest_rps(self, service: str) -> Optional[float]:
        samples = self._throughput_samples.get(service, [])
        return samples[-1].rps if samples else None

    def mean_rps(self, service: str) -> Optional[float]:
        samples = self._throughput_samples.get(service, [])
        if not samples:
            return None
        return statistics.mean(s.rps for s in samples)

    def throughput_delta_pct(self, service: str) -> Optional[float]:
        """
        Compare latest RPS to baseline.
        Negative = throughput drop, positive = increase.
        """
        baseline = self._baseline_rps.get(service)
        latest = self.latest_rps(service)
        if baseline is None or latest is None or baseline == 0:
            return None
        return (latest - baseline) / baseline * 100

    # ── Anomaly Detection ─────────────────────────────────────────────────────

    def detect_latency_anomalies(self, service: str) -> List[PerformanceAnomaly]:
        thresholds = self._thresholds.get(service)
        if thresholds is None:
            return []

        anomalies: List[PerformanceAnomaly] = []
        checks: List[Tuple[str, Optional[float], float]] = [
            ("p99", self.p99(service), thresholds.p99_ms),
            ("p95", self.p95(service), thresholds.p95_ms),
            ("p50", self.p50(service), thresholds.p50_ms),
            ("max", self.max_latency(service), thresholds.max_ms),
        ]
        for label, value, limit in checks:
            if value is not None and value > limit:
                anomalies.append(PerformanceAnomaly(
                    service=service,
                    anomaly_type=AnomalyType.LATENCY_SPIKE,
                    observed_value=value,
                    threshold=limit,
                    message=f"{label} latency {value:.2f}ms exceeds threshold {limit:.2f}ms",
                ))
        return anomalies

    def detect_throughput_anomalies(self, service: str, drop_threshold_pct: float = 20.0) -> List[PerformanceAnomaly]:
        delta = self.throughput_delta_pct(service)
        if delta is None:
            return []
        if delta <= -drop_threshold_pct:
            latest = self.latest_rps(service)
            baseline = self._baseline_rps.get(service, 0)
            return [PerformanceAnomaly(
                service=service,
                anomaly_type=AnomalyType.THROUGHPUT_DROP,
                observed_value=latest or 0,
                threshold=baseline * (1 - drop_threshold_pct / 100),
                message=f"Throughput dropped {abs(delta):.1f}% below baseline",
            )]
        return []

    def detect_all_anomalies(self, service: str) -> List[PerformanceAnomaly]:
        return self.detect_latency_anomalies(service) + self.detect_throughput_anomalies(service)

    # ── Reporting ─────────────────────────────────────────────────────────────

    def latency_report(self, service: str) -> Dict:
        return {
            "service": service,
            "sample_count": self.sample_count(service),
            "p50_ms": self.p50(service),
            "p95_ms": self.p95(service),
            "p99_ms": self.p99(service),
            "p999_ms": self.p999(service),
            "max_ms": self.max_latency(service),
            "min_ms": self.min_latency(service),
            "mean_ms": self.mean_latency(service),
            "stddev_ms": self.stddev_latency(service),
        }

    def throughput_report(self, service: str) -> Dict:
        return {
            "service": service,
            "latest_rps": self.latest_rps(service),
            "mean_rps": self.mean_rps(service),
            "baseline_rps": self._baseline_rps.get(service),
            "delta_pct": self.throughput_delta_pct(service),
        }

    def is_within_sla(self, service: str) -> Optional[bool]:
        """True if no latency anomalies detected."""
        thresholds = self._thresholds.get(service)
        if thresholds is None or self.sample_count(service) == 0:
            return None
        return len(self.detect_latency_anomalies(service)) == 0
