"""Tests for reliability_monitor.py — 32 tests."""
import pytest
from sre.reliability_monitor import (
    BurnRateAlert,
    BurnRateSeverity,
    HealthStatus,
    ReliabilityMonitor,
    ServiceMetrics,
    SLOConfig,
)


# ── SLOConfig ─────────────────────────────────────────────────────────────────

class TestSLOConfig:
    def test_creation(self):
        cfg = SLOConfig("trading-api", 0.9997)
        assert cfg.service_name == "trading-api"

    def test_target_stored(self):
        cfg = SLOConfig("trading-api", 0.9997)
        assert cfg.target == 0.9997

    def test_error_budget_ratio(self):
        cfg = SLOConfig("trading-api", 0.9997)
        assert abs(cfg.error_budget_ratio - 0.0003) < 1e-9

    def test_error_budget_minutes_30d(self):
        cfg = SLOConfig("trading-api", 0.9997, window_days=30)
        expected = 30 * 24 * 60 * 0.0003
        assert abs(cfg.error_budget_minutes - expected) < 1e-6

    def test_error_budget_minutes_7d(self):
        cfg = SLOConfig("trading-api", 0.9990, window_days=7)
        expected = 7 * 24 * 60 * 0.0010
        assert abs(cfg.error_budget_minutes - expected) < 1e-6

    def test_invalid_target_zero(self):
        with pytest.raises(ValueError):
            SLOConfig("svc", 0.0)

    def test_invalid_target_one(self):
        with pytest.raises(ValueError):
            SLOConfig("svc", 1.0)

    def test_invalid_window(self):
        with pytest.raises(ValueError):
            SLOConfig("svc", 0.99, window_days=0)

    def test_label(self):
        cfg = SLOConfig("svc", 0.99)
        assert "svc" in cfg.label()


# ── ServiceMetrics ────────────────────────────────────────────────────────────

class TestServiceMetrics:
    def test_success_rate(self):
        m = ServiceMetrics("svc", total_requests=1000, failed_requests=1)
        assert abs(m.success_rate - 0.999) < 1e-9

    def test_error_rate(self):
        m = ServiceMetrics("svc", total_requests=1000, failed_requests=3)
        assert abs(m.error_rate - 0.003) < 1e-9

    def test_zero_requests_success_rate(self):
        m = ServiceMetrics("svc", total_requests=0, failed_requests=0)
        assert m.success_rate == 1.0

    def test_is_empty(self):
        m = ServiceMetrics("svc", total_requests=0, failed_requests=0)
        assert m.is_empty()

    def test_not_empty(self):
        m = ServiceMetrics("svc", total_requests=100, failed_requests=0)
        assert not m.is_empty()


# ── ReliabilityMonitor ────────────────────────────────────────────────────────

class TestReliabilityMonitor:
    def setup_method(self):
        self.monitor = ReliabilityMonitor()
        self.cfg = SLOConfig("trading-api", 0.9997)
        self.monitor.register_slo(self.cfg)

    def test_register_and_get_slo(self):
        assert self.monitor.get_slo("trading-api") is not None

    def test_list_services(self):
        assert "trading-api" in self.monitor.list_services()

    def test_remove_slo(self):
        self.monitor.register_slo(SLOConfig("temp-svc", 0.99))
        result = self.monitor.remove_slo("temp-svc")
        assert result is True
        assert self.monitor.get_slo("temp-svc") is None

    def test_remove_nonexistent_slo(self):
        assert self.monitor.remove_slo("nonexistent") is False

    def test_record_and_retrieve_metrics(self):
        m = ServiceMetrics("trading-api", 10000, 3)
        self.monitor.record_metrics(m)
        assert self.monitor.get_latest_metrics("trading-api") is m

    def test_slo_met_true(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 0))
        assert self.monitor.is_slo_met("trading-api") is True

    def test_slo_met_false(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 100))
        assert self.monitor.is_slo_met("trading-api") is False

    def test_slo_unregistered_service(self):
        assert self.monitor.is_slo_met("unknown-svc") is None

    def test_error_budget_consumed(self):
        # 3 failures out of 10000 => error_rate = 0.0003 = exactly budget
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 3))
        consumed = self.monitor.error_budget_consumed_pct("trading-api")
        assert consumed is not None
        assert abs(consumed - 100.0) < 1.0  # 100% consumed

    def test_error_budget_remaining(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 0))
        remaining = self.monitor.error_budget_remaining_pct("trading-api")
        assert remaining is not None
        assert remaining == pytest.approx(100.0, abs=0.1)

    def test_burn_rate_below_threshold(self):
        # 0 failures => burn rate = 0
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 0))
        br = self.monitor.compute_burn_rate("trading-api")
        assert br == pytest.approx(0.0)

    def test_burn_rate_exceeds_critical(self):
        # Many failures => high burn rate
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 1000))
        br = self.monitor.compute_burn_rate("trading-api")
        assert br is not None and br > 14.4

    def test_health_healthy(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 0))
        assert self.monitor.compute_health("trading-api") == HealthStatus.HEALTHY

    def test_health_critical(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 500))
        assert self.monitor.compute_health("trading-api") == HealthStatus.CRITICAL

    def test_aggregate_health_no_services(self):
        empty_monitor = ReliabilityMonitor()
        assert empty_monitor.aggregate_health() == HealthStatus.UNKNOWN

    def test_metrics_count(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 1000, 0))
        self.monitor.record_metrics(ServiceMetrics("trading-api", 1000, 1))
        assert self.monitor.get_metrics_count("trading-api") == 2

    def test_generate_report_keys(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 1000, 0))
        report = self.monitor.generate_report("trading-api")
        for key in ("service", "slo_target", "health", "burn_rate", "slo_met"):
            assert key in report

    def test_generate_report_unregistered(self):
        report = self.monitor.generate_report("unknown-svc")
        assert "error" in report

    def test_burn_rate_alerts_page(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 10000, 1000))
        alerts = self.monitor.evaluate_burn_rate_alerts("trading-api")
        assert len(alerts) > 0
        assert alerts[0].severity == BurnRateSeverity.PAGE

    def test_health_summary_returns_dict(self):
        self.monitor.record_metrics(ServiceMetrics("trading-api", 1000, 0))
        summary = self.monitor.health_summary()
        assert isinstance(summary, dict)
        assert "trading-api" in summary
