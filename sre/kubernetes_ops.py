"""
Kubernetes SRE operations: cluster health, scaling, disruption budgets, HPA management.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from enum import Enum
from datetime import datetime


class PodPhase(Enum):
    PENDING = "Pending"
    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"
    UNKNOWN = "Unknown"


class NodeCondition(Enum):
    READY = "Ready"
    MEMORY_PRESSURE = "MemoryPressure"
    DISK_PRESSURE = "DiskPressure"
    PID_PRESSURE = "PIDPressure"
    NETWORK_UNAVAILABLE = "NetworkUnavailable"


@dataclass
class PodSpec:
    name: str
    namespace: str
    phase: PodPhase
    ready: bool
    restart_count: int = 0
    node_name: str = ""
    labels: Dict[str, str] = field(default_factory=dict)

    @property
    def is_healthy(self) -> bool:
        return self.phase == PodPhase.RUNNING and self.ready

    @property
    def is_crash_looping(self) -> bool:
        return self.restart_count >= 3


@dataclass
class NodeSpec:
    name: str
    conditions: Dict[NodeCondition, bool]
    cpu_allocatable: float  # millicores
    memory_allocatable: float  # MiB
    cpu_used: float = 0.0
    memory_used: float = 0.0

    @property
    def is_ready(self) -> bool:
        return self.conditions.get(NodeCondition.READY, False)

    @property
    def cpu_utilisation_pct(self) -> float:
        if self.cpu_allocatable == 0:
            return 0.0
        return (self.cpu_used / self.cpu_allocatable) * 100

    @property
    def memory_utilisation_pct(self) -> float:
        if self.memory_allocatable == 0:
            return 0.0
        return (self.memory_used / self.memory_allocatable) * 100

    @property
    def is_under_pressure(self) -> bool:
        return (
            self.conditions.get(NodeCondition.MEMORY_PRESSURE, False) or
            self.conditions.get(NodeCondition.DISK_PRESSURE, False) or
            self.conditions.get(NodeCondition.PID_PRESSURE, False)
        )


@dataclass
class HPASpec:
    """Horizontal Pod Autoscaler specification."""
    name: str
    namespace: str
    target_deployment: str
    min_replicas: int
    max_replicas: int
    current_replicas: int
    desired_replicas: int
    cpu_target_pct: int = 70
    current_cpu_pct: int = 0

    @property
    def is_at_max(self) -> bool:
        return self.current_replicas >= self.max_replicas

    @property
    def is_at_min(self) -> bool:
        return self.current_replicas <= self.min_replicas

    @property
    def scaling_needed(self) -> bool:
        return self.current_replicas != self.desired_replicas


@dataclass
class PDBSpec:
    """Pod Disruption Budget specification."""
    name: str
    namespace: str
    selector: Dict[str, str]
    min_available: Optional[int] = None
    max_unavailable: Optional[int] = None
    current_healthy: int = 0
    desired_healthy: int = 0

    @property
    def is_disruption_allowed(self) -> bool:
        if self.min_available is not None:
            return self.current_healthy > self.min_available
        if self.max_unavailable is not None:
            unavailable = self.desired_healthy - self.current_healthy
            return unavailable < self.max_unavailable
        return True

    def is_valid(self) -> bool:
        return bool(self.name and self.namespace and self.selector)


class ClusterHealthChecker:
    """Evaluates overall Kubernetes cluster health."""

    def __init__(self, pods: List[PodSpec], nodes: List[NodeSpec]):
        self.pods = pods
        self.nodes = nodes

    @property
    def total_pods(self) -> int:
        return len(self.pods)

    @property
    def running_pods(self) -> int:
        return sum(1 for p in self.pods if p.is_healthy)

    @property
    def crashed_pods(self) -> int:
        return sum(1 for p in self.pods if p.is_crash_looping)

    @property
    def ready_nodes(self) -> int:
        return sum(1 for n in self.nodes if n.is_ready)

    @property
    def cluster_health_score(self) -> float:
        if not self.pods and not self.nodes:
            return 1.0
        pod_score = self.running_pods / self.total_pods if self.total_pods > 0 else 1.0
        node_score = self.ready_nodes / len(self.nodes) if self.nodes else 1.0
        return (pod_score + node_score) / 2

    def get_unhealthy_pods(self) -> List[PodSpec]:
        return [p for p in self.pods if not p.is_healthy]

    def get_crash_looping_pods(self) -> List[PodSpec]:
        return [p for p in self.pods if p.is_crash_looping]

    def get_pressured_nodes(self) -> List[NodeSpec]:
        return [n for n in self.nodes if n.is_under_pressure]

    def is_cluster_healthy(self, min_score: float = 0.95) -> bool:
        return self.cluster_health_score >= min_score

    def summary(self) -> Dict:
        return {
            "total_pods": self.total_pods,
            "running_pods": self.running_pods,
            "crashed_pods": self.crashed_pods,
            "total_nodes": len(self.nodes),
            "ready_nodes": self.ready_nodes,
            "health_score": round(self.cluster_health_score, 4),
            "is_healthy": self.is_cluster_healthy(),
        }


class ScalingManager:
    """Manages HPA scaling decisions."""

    def __init__(self):
        self._hpas: Dict[str, HPASpec] = {}
        self._scaling_events: List[Dict] = []

    def register_hpa(self, hpa: HPASpec) -> None:
        self._hpas[hpa.name] = hpa

    def get_hpa(self, name: str) -> Optional[HPASpec]:
        return self._hpas.get(name)

    def list_hpas(self) -> List[str]:
        return list(self._hpas.keys())

    def scale_up(self, hpa_name: str, reason: str = "") -> Dict:
        hpa = self._hpas.get(hpa_name)
        if not hpa:
            return {"success": False, "error": f"HPA {hpa_name} not found"}
        if hpa.is_at_max:
            return {"success": False, "error": "Already at max replicas", "replicas": hpa.current_replicas}
        new_count = min(hpa.current_replicas + 1, hpa.max_replicas)
        old_count = hpa.current_replicas
        hpa.current_replicas = new_count
        event = {
            "hpa": hpa_name,
            "action": "scale_up",
            "from": old_count,
            "to": new_count,
            "reason": reason,
            "timestamp": datetime.utcnow().isoformat(),
        }
        self._scaling_events.append(event)
        return {"success": True, "from": old_count, "to": new_count}

    def scale_down(self, hpa_name: str, reason: str = "") -> Dict:
        hpa = self._hpas.get(hpa_name)
        if not hpa:
            return {"success": False, "error": f"HPA {hpa_name} not found"}
        if hpa.is_at_min:
            return {"success": False, "error": "Already at min replicas", "replicas": hpa.current_replicas}
        new_count = max(hpa.current_replicas - 1, hpa.min_replicas)
        old_count = hpa.current_replicas
        hpa.current_replicas = new_count
        event = {
            "hpa": hpa_name,
            "action": "scale_down",
            "from": old_count,
            "to": new_count,
            "reason": reason,
            "timestamp": datetime.utcnow().isoformat(),
        }
        self._scaling_events.append(event)
        return {"success": True, "from": old_count, "to": new_count}

    def get_scaling_history(self) -> List[Dict]:
        return list(self._scaling_events)

    def hpas_needing_scaling(self) -> List[str]:
        return [name for name, hpa in self._hpas.items() if hpa.scaling_needed]


class DisruptionBudgetEnforcer:
    """Enforces Pod Disruption Budgets during operations."""

    def __init__(self):
        self._pdbs: Dict[str, PDBSpec] = {}

    def register_pdb(self, pdb: PDBSpec) -> None:
        if not pdb.is_valid():
            raise ValueError(f"Invalid PDB: {pdb.name}")
        self._pdbs[pdb.name] = pdb

    def get_pdb(self, name: str) -> Optional[PDBSpec]:
        return self._pdbs.get(name)

    def list_pdbs(self) -> List[str]:
        return list(self._pdbs.keys())

    def can_disrupt(self, pdb_name: str) -> Tuple[bool, str]:
        pdb = self._pdbs.get(pdb_name)
        if not pdb:
            return False, f"PDB {pdb_name} not found"
        if pdb.is_disruption_allowed:
            return True, "Disruption allowed"
        return False, "Disruption would violate PDB constraints"

    def simulate_disruption(self, pdb_name: str, count: int = 1) -> Dict:
        allowed, reason = self.can_disrupt(pdb_name)
        return {
            "pdb": pdb_name,
            "disruption_count": count,
            "allowed": allowed,
            "reason": reason,
        }
