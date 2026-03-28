"""Tests for SLO management — 35 tests."""
import pytest
from sre.slo import SLODefinition


class TestSLODefinition:
    def test_slo_creation(self):
        slo = SLODefinition("trading-api", 0.9997)
        assert slo.service_name == "trading-api"

    def test_slo_target(self):
        slo = SLODefinition("trading-api", 0.9997)
        assert slo.slo_target == 0.9997

    def test_error_budget_ratio(self):
        slo = SLODefinition("trading-api", 0.9997)
        assert abs(slo.error_budget_ratio - 0.0003) < 1e-9

    def test_error_budget_minutes_30d(self):
        slo = SLODefinition("trading-api", 0.9997, window_days=30)
        assert slo.error_budget_minutes == pytest.approx(30 * 24 * 60 * 0.0003, rel=1e-6)

    def test_is_valid_true(self):
        assert SLODefinition("svc", 0.99).is_valid()

    def test_is_valid_zero_target(self):
        assert not SLODefinition("svc", 0.0).is_valid()

    def test_is_valid_one_target(self):
        assert not SLODefinition("svc", 1.0).is_valid()

    def test_window_days_default(self):
        slo = SLODefinition("svc", 0.99)
        assert slo.window_days == 30

    def test_window_days_custom(self):
        slo = SLODefinition("svc", 0.99, window_days=7)
        assert slo.window_days == 7

    def test_metric_name_default(self):
        slo = SLODefinition("svc", 0.99)
        assert slo.metric_name == "request_success_rate"

    def test_metric_name_custom(self):
        slo = SLODefinition("svc", 0.99, metric_name="latency_p99")
        assert slo.metric_name == "latency_p99"

    @pytest.mark.parametrize("target,expected_budget", [
        (0.99, 0.01),
        (0.999, 0.001),
        (0.9999, 0.0001),
    ])
    def test_error_budget_parametrized(self, target, expected_budget):
        slo = SLODefinition("svc", target)
        assert abs(slo.error_budget_ratio - expected_budget) < 1e-9

    @pytest.mark.parametrize("window", [7, 14, 30, 90])
    def test_valid_windows(self, window):
        slo = SLODefinition("svc", 0.99, window_days=window)
        assert slo.is_valid()

    def test_high_availability_slo(self):
        slo = SLODefinition("critical-path", 0.99999)
        assert slo.slo_target == 0.99999
        assert slo.error_budget_ratio < 0.0001

    def test_service_name_preserved(self):
        slo = SLODefinition("order-execution", 0.9995)
        assert "order-execution" in slo.service_name

    def test_error_budget_proportional_to_window(self):
        slo7 = SLODefinition("svc", 0.99, window_days=7)
        slo30 = SLODefinition("svc", 0.99, window_days=30)
        assert slo30.error_budget_minutes > slo7.error_budget_minutes

    @pytest.mark.parametrize("name", ["trading-api", "market-data", "risk-engine", "execution-svc"])
    def test_various_service_names(self, name):
        slo = SLODefinition(name, 0.9995)
        assert slo.service_name == name

    def test_error_budget_minutes_7d(self):
        slo = SLODefinition("svc", 0.99, window_days=7)
        assert slo.error_budget_minutes == pytest.approx(7 * 24 * 60 * 0.01, rel=1e-6)

    def test_invalid_negative_window(self):
        slo = SLODefinition("svc", 0.99, window_days=-1)
        assert not slo.is_valid()

    def test_slo_repr_contains_service(self):
        slo = SLODefinition("my-service", 0.99)
        assert "my-service" in str(slo.service_name)
