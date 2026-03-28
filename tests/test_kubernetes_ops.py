"""Tests for Kubernetes operations module — 35 tests."""
import pytest
from sre.kubernetes_ops import (
    PodPhase, NodeCondition, PodSpec, NodeSpec, HPASpec, PDBSpec,
    ClusterHealthChecker, ScalingManager, DisruptionBudgetEnforcer,
)


# ── PodSpec tests ─────────────────────────────────────────────────────────────

class TestPodSpec:
    def _pod(self, phase=PodPhase.RUNNING, ready=True, restarts=0):
        return PodSpec("pod-1", "default", phase, ready, restart_count=restarts)

    def test_healthy_pod(self):
        assert self._pod().is_healthy

    def test_unhealthy_not_ready(self):
        assert not self._pod(ready=False).is_healthy

    def test_unhealthy_failed_phase(self):
        assert not self._pod(phase=PodPhase.FAILED).is_healthy

    def test_crash_looping_threshold(self):
        assert self._pod(restarts=3).is_crash_looping

    def test_not_crash_looping_below_threshold(self):
        assert not self._pod(restarts=2).is_crash_looping

    def test_pending_pod_not_healthy(self):
        assert not self._pod(phase=PodPhase.PENDING).is_healthy

    def test_pod_labels_default_empty(self):
        assert self._pod().labels == {}

    def test_pod_node_name_default_empty(self):
        assert self._pod().node_name == ""

    @pytest.mark.parametrize("phase", list(PodPhase))
    def test_all_pod_phases_exist(self, phase):
        pod = PodSpec("p", "ns", phase, True)
        assert pod.phase == phase


# ── NodeSpec tests ────────────────────────────────────────────────────────────

class TestNodeSpec:
    def _node(self, ready=True, mem_pressure=False, disk_pressure=False, cpu_used=0.0):
        conds = {
            NodeCondition.READY: ready,
            NodeCondition.MEMORY_PRESSURE: mem_pressure,
            NodeCondition.DISK_PRESSURE: disk_pressure,
        }
        return NodeSpec("node-1", conds, cpu_allocatable=4000.0, memory_allocatable=8192.0,
                        cpu_used=cpu_used, memory_used=0.0)

    def test_ready_node(self):
        assert self._node().is_ready

    def test_not_ready_node(self):
        assert not self._node(ready=False).is_ready

    def test_cpu_utilisation_calc(self):
        node = self._node(cpu_used=2000.0)
        assert node.cpu_utilisation_pct == pytest.approx(50.0)

    def test_no_pressure_by_default(self):
        assert not self._node().is_under_pressure

    def test_mem_pressure_detected(self):
        assert self._node(mem_pressure=True).is_under_pressure

    def test_disk_pressure_detected(self):
        assert self._node(disk_pressure=True).is_under_pressure

    def test_zero_cpu_allocatable(self):
        node = NodeSpec("n", {NodeCondition.READY: True}, 0.0, 8192.0, cpu_used=500.0)
        assert node.cpu_utilisation_pct == 0.0


# ── HPASpec tests ─────────────────────────────────────────────────────────────

class TestHPASpec:
    def _hpa(self, current=3, desired=3, min_r=1, max_r=10):
        return HPASpec("hpa-1", "default", "svc", min_r, max_r, current, desired)

    def test_not_at_max(self):
        assert not self._hpa().is_at_max

    def test_at_max(self):
        assert self._hpa(current=10, desired=10).is_at_max

    def test_at_min(self):
        assert self._hpa(current=1, desired=1).is_at_min

    def test_not_at_min(self):
        assert not self._hpa().is_at_min

    def test_scaling_needed(self):
        assert self._hpa(current=3, desired=5).scaling_needed

    def test_no_scaling_needed(self):
        assert not self._hpa().scaling_needed


# ── ClusterHealthChecker tests ────────────────────────────────────────────────

class TestClusterHealthChecker:
    def _healthy_pod(self, name="pod-1"):
        return PodSpec(name, "default", PodPhase.RUNNING, True)

    def _ready_node(self, name="node-1"):
        return NodeSpec(name, {NodeCondition.READY: True}, 4000.0, 8192.0)

    def test_empty_cluster_health_score(self):
        checker = ClusterHealthChecker([], [])
        assert checker.cluster_health_score == 1.0

    def test_all_healthy_pods(self):
        pods = [self._healthy_pod("pod-1"), self._healthy_pod("pod-2")]
        checker = ClusterHealthChecker(pods, [self._ready_node()])
        assert checker.running_pods == 2

    def test_crashed_pods_count(self):
        pod = PodSpec("pod-crash", "default", PodPhase.RUNNING, True, restart_count=5)
        checker = ClusterHealthChecker([pod], [])
        assert checker.crashed_pods == 1

    def test_get_unhealthy_pods(self):
        good = self._healthy_pod("good")
        bad = PodSpec("bad", "default", PodPhase.FAILED, False)
        checker = ClusterHealthChecker([good, bad], [])
        assert len(checker.get_unhealthy_pods()) == 1

    def test_ready_nodes_count(self):
        nodes = [self._ready_node("n1"), self._ready_node("n2")]
        checker = ClusterHealthChecker([], nodes)
        assert checker.ready_nodes == 2

    def test_summary_keys(self):
        checker = ClusterHealthChecker([self._healthy_pod()], [self._ready_node()])
        s = checker.summary()
        assert "total_pods" in s and "health_score" in s and "is_healthy" in s


# ── ScalingManager tests ──────────────────────────────────────────────────────

class TestScalingManager:
    def _hpa(self, current=3, min_r=1, max_r=10):
        return HPASpec("hpa-test", "default", "svc", min_r, max_r, current, current)

    def test_register_and_get(self):
        mgr = ScalingManager()
        hpa = self._hpa()
        mgr.register_hpa(hpa)
        assert mgr.get_hpa("hpa-test") is not None

    def test_scale_up_success(self):
        mgr = ScalingManager()
        mgr.register_hpa(self._hpa(current=3))
        result = mgr.scale_up("hpa-test")
        assert result["success"] and result["to"] == 4

    def test_scale_up_at_max(self):
        mgr = ScalingManager()
        mgr.register_hpa(self._hpa(current=10, max_r=10))
        result = mgr.scale_up("hpa-test")
        assert not result["success"]

    def test_scale_down_success(self):
        mgr = ScalingManager()
        mgr.register_hpa(self._hpa(current=3))
        result = mgr.scale_down("hpa-test")
        assert result["success"] and result["to"] == 2

    def test_scale_down_at_min(self):
        mgr = ScalingManager()
        mgr.register_hpa(self._hpa(current=1, min_r=1))
        result = mgr.scale_down("hpa-test")
        assert not result["success"]

    def test_scaling_history_recorded(self):
        mgr = ScalingManager()
        mgr.register_hpa(self._hpa())
        mgr.scale_up("hpa-test")
        assert len(mgr.get_scaling_history()) == 1

    def test_scale_unknown_hpa(self):
        mgr = ScalingManager()
        result = mgr.scale_up("nonexistent")
        assert not result["success"]
