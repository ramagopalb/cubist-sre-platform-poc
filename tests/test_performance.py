"""Tests for performance_tracker.py — 33 tests."""
import pytest
from sre.performance_tracker import (
    AnomalyType,
    LatencySample,
    LatencyThresholds,
    PerformanceTracker,
    ThroughputSample,
)


# ── LatencySample ─────────────────────────────────────────────────────────────

class TestLatencySample:
    def test_creation(self):
        s = LatencySample(service="order-svc", value_ms=5.0)
        assert s.value_ms == 5.0

    def test_negative_latency_raises(self):
        with pytest.raises(ValueError):
            LatencySample(service="svc", value_ms=-1.0)

    def test_zero_latency_ok(self):
        s = LatencySample(service="svc", value_ms=0.0)
        assert s.value_ms == 0.0


# ── LatencyThresholds ─────────────────────────────────────────────────────────

class TestLatencyThresholds:
    def test_default_creation(self):
        t = LatencyThresholds()
        assert t.p50_ms <= t.p95_ms <= t.p99_ms

    def test_invalid_order_raises(self):
        with pytest.raises(ValueError):
            LatencyThresholds(p50_ms=50.0, p95_ms=10.0, p99_ms=100.0)


# ── ThroughputSample ──────────────────────────────────────────────────────────

class TestThroughputSample:
    def test_negative_rps_raises(self):
        with pytest.raises(ValueError):
            ThroughputSample(service="svc", rps=-1.0)

    def test_valid_rps(self):
        s = ThroughputSample(service="svc", rps=1000.0)
        assert s.rps == 1000.0


# ── PerformanceTracker — Latency ──────────────────────────────────────────────

class TestPerformanceTrackerLatency:
    def setup_method(self):
        self.tracker = PerformanceTracker()
        values = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10,
                  15, 20, 25, 30, 35, 40, 45, 50, 60, 100]
        for v in values:
            self.tracker.record_latency(LatencySample(service="order-svc", value_ms=float(v)))

    def test_sample_count(self):
        assert self.tracker.sample_count("order-svc") == 20

    def test_p50_in_range(self):
        p50 = self.tracker.p50("order-svc")
        assert p50 is not None
        assert 5.0 <= p50 <= 20.0

    def test_p95_gt_p50(self):
        assert self.tracker.p95("order-svc") > self.tracker.p50("order-svc")

    def test_p99_gt_p95(self):
        assert self.tracker.p99("order-svc") >= self.tracker.p95("order-svc")

    def test_max_latency(self):
        assert self.tracker.max_latency("order-svc") == 100.0

    def test_min_latency(self):
        assert self.tracker.min_latency("order-svc") == 1.0

    def test_mean_latency_positive(self):
        mean = self.tracker.mean_latency("order-svc")
        assert mean is not None and mean > 0

    def test_stddev_latency_positive(self):
        std = self.tracker.stddev_latency("order-svc")
        assert std is not None and std > 0

    def test_no_samples_returns_none(self):
        assert self.tracker.p50("unknown-svc") is None
        assert self.tracker.p99("unknown-svc") is None
        assert self.tracker.max_latency("unknown-svc") is None

    def test_record_bulk(self):
        t = PerformanceTracker()
        t.record_latencies_bulk("bulk-svc", [1.0, 2.0, 3.0])
        assert t.sample_count("bulk-svc") == 3

    def test_p999_lte_max(self):
        p999 = self.tracker.p999("order-svc")
        mx = self.tracker.max_latency("order-svc")
        assert p999 is not None and mx is not None
        assert p999 <= mx


# ── PerformanceTracker — Thresholds and Anomalies ────────────────────────────

class TestPerformanceTrackerAnomalies:
    def setup_method(self):
        self.tracker = PerformanceTracker()
        self.tracker.set_thresholds("order-svc", LatencyThresholds(
            p50_ms=10.0, p95_ms=30.0, p99_ms=50.0, max_ms=200.0
        ))

    def test_no_anomaly_within_sla(self):
        for v in [1, 2, 3, 4, 5]:
            self.tracker.record_latency(LatencySample("order-svc", float(v)))
        assert self.tracker.detect_latency_anomalies("order-svc") == []

    def test_p99_anomaly_detected(self):
        for v in range(100):
            self.tracker.record_latency(LatencySample("order-svc", 60.0))
        anomalies = self.tracker.detect_latency_anomalies("order-svc")
        assert any(a.anomaly_type == AnomalyType.LATENCY_SPIKE for a in anomalies)

    def test_no_thresholds_returns_empty(self):
        self.tracker.record_latency(LatencySample("other-svc", 999.0))
        assert self.tracker.detect_latency_anomalies("other-svc") == []

    def test_is_within_sla_true(self):
        for v in [1, 2, 3]:
            self.tracker.record_latency(LatencySample("order-svc", float(v)))
        assert self.tracker.is_within_sla("order-svc") is True

    def test_is_within_sla_false(self):
        for v in range(100):
            self.tracker.record_latency(LatencySample("order-svc", 100.0))
        assert self.tracker.is_within_sla("order-svc") is False

    def test_is_within_sla_no_samples(self):
        assert self.tracker.is_within_sla("order-svc") is None


# ── PerformanceTracker — Throughput ──────────────────────────────────────────

class TestPerformanceTrackerThroughput:
    def setup_method(self):
        self.tracker = PerformanceTracker()
        self.tracker.set_baseline_rps("order-svc", 1000.0)

    def test_latest_rps(self):
        self.tracker.record_throughput(ThroughputSample("order-svc", 950.0))
        assert self.tracker.latest_rps("order-svc") == 950.0

    def test_mean_rps(self):
        for rps in [900.0, 1000.0, 1100.0]:
            self.tracker.record_throughput(ThroughputSample("order-svc", rps))
        assert self.tracker.mean_rps("order-svc") == pytest.approx(1000.0)

    def test_throughput_delta_drop(self):
        self.tracker.record_throughput(ThroughputSample("order-svc", 700.0))
        delta = self.tracker.throughput_delta_pct("order-svc")
        assert delta is not None and delta < 0

    def test_throughput_anomaly_detected(self):
        self.tracker.record_throughput(ThroughputSample("order-svc", 500.0))
        anomalies = self.tracker.detect_throughput_anomalies("order-svc")
        assert len(anomalies) > 0
        assert anomalies[0].anomaly_type == AnomalyType.THROUGHPUT_DROP

    def test_no_throughput_anomaly_within_threshold(self):
        self.tracker.record_throughput(ThroughputSample("order-svc", 950.0))
        assert self.tracker.detect_throughput_anomalies("order-svc") == []

    def test_no_samples_returns_none(self):
        assert self.tracker.latest_rps("order-svc") is None
        assert self.tracker.throughput_delta_pct("order-svc") is None

    def test_invalid_baseline_raises(self):
        with pytest.raises(ValueError):
            self.tracker.set_baseline_rps("svc", -1.0)

    def test_latency_report_keys(self):
        self.tracker.record_latency(LatencySample("order-svc", 5.0))
        report = self.tracker.latency_report("order-svc")
        for key in ("service", "p50_ms", "p95_ms", "p99_ms", "max_ms"):
            assert key in report

    def test_throughput_report_keys(self):
        self.tracker.record_throughput(ThroughputSample("order-svc", 1000.0))
        report = self.tracker.throughput_report("order-svc")
        for key in ("service", "latest_rps", "mean_rps", "baseline_rps"):
            assert key in report
