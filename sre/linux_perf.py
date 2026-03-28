"""
Linux performance tuning utilities for low-latency trading infrastructure.
CPU affinity, NUMA topology, network buffer tuning, IRQ balancing.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from enum import Enum
import math


class SchedulingPolicy(Enum):
    NORMAL = "SCHED_OTHER"
    FIFO = "SCHED_FIFO"       # Real-time FIFO
    RR = "SCHED_RR"           # Real-time round-robin
    BATCH = "SCHED_BATCH"     # Batch processing
    IDLE = "SCHED_IDLE"       # Idle priority


class NUMAPolicy(Enum):
    LOCAL = "local"           # Prefer local NUMA node
    INTERLEAVE = "interleave" # Spread across all nodes
    PREFERRED = "preferred"   # Prefer specific node
    BIND = "bind"             # Bind to specific nodes


@dataclass
class CPUAffinityConfig:
    """CPU affinity configuration for a process/thread."""
    process_name: str
    cpu_list: List[int]  # CPU core numbers
    scheduling_policy: SchedulingPolicy = SchedulingPolicy.NORMAL
    priority: int = 0  # -20 to 19 for nice, 1-99 for RT

    def validate(self) -> Tuple[bool, str]:
        if not self.cpu_list:
            return False, "CPU list cannot be empty"
        if self.scheduling_policy in (SchedulingPolicy.FIFO, SchedulingPolicy.RR):
            if not 1 <= self.priority <= 99:
                return False, "RT priority must be 1-99"
        elif self.scheduling_policy == SchedulingPolicy.NORMAL:
            if not -20 <= self.priority <= 19:
                return False, "Nice value must be -20 to 19"
        return True, "Valid"

    def to_taskset_cmd(self) -> str:
        cpu_mask = ",".join(str(c) for c in sorted(self.cpu_list))
        return f"taskset -cp {cpu_mask} $(pgrep {self.process_name})"

    def to_chrt_cmd(self) -> str:
        if self.scheduling_policy == SchedulingPolicy.FIFO:
            return f"chrt -f {self.priority} -p $(pgrep {self.process_name})"
        elif self.scheduling_policy == SchedulingPolicy.RR:
            return f"chrt -r {self.priority} -p $(pgrep {self.process_name})"
        return f"chrt -o 0 -p $(pgrep {self.process_name})"


@dataclass
class NUMATopology:
    """NUMA topology information for a server."""
    node_count: int
    cores_per_node: int
    memory_per_node_gib: float

    def get_node_for_core(self, core_id: int) -> int:
        return core_id // self.cores_per_node

    def get_cores_for_node(self, node_id: int) -> List[int]:
        start = node_id * self.cores_per_node
        return list(range(start, start + self.cores_per_node))

    def is_local_access(self, process_core: int, memory_node: int) -> bool:
        return self.get_node_for_core(process_core) == memory_node

    @property
    def total_cores(self) -> int:
        return self.node_count * self.cores_per_node

    @property
    def total_memory_gib(self) -> float:
        return self.node_count * self.memory_per_node_gib


@dataclass
class NetworkTuningConfig:
    """Linux kernel network stack tuning for low-latency."""
    interface: str
    # Socket buffer sizes
    rmem_max_bytes: int = 134217728   # 128 MiB
    wmem_max_bytes: int = 134217728
    rmem_default_bytes: int = 67108864
    wmem_default_bytes: int = 67108864
    # TCP specific
    tcp_timestamps: bool = False    # Disable for minimal overhead
    tcp_sack: bool = True
    tcp_window_scaling: bool = True
    # Queue depths
    txqueuelen: int = 10000
    netdev_max_backlog: int = 250000

    def to_sysctl_params(self) -> Dict[str, str]:
        return {
            "net.core.rmem_max": str(self.rmem_max_bytes),
            "net.core.wmem_max": str(self.wmem_max_bytes),
            "net.core.rmem_default": str(self.rmem_default_bytes),
            "net.core.wmem_default": str(self.wmem_default_bytes),
            "net.ipv4.tcp_timestamps": "0" if not self.tcp_timestamps else "1",
            "net.ipv4.tcp_sack": "1" if self.tcp_sack else "0",
            "net.ipv4.tcp_window_scaling": "1" if self.tcp_window_scaling else "0",
            "net.core.netdev_max_backlog": str(self.netdev_max_backlog),
        }

    def to_ip_link_cmd(self) -> str:
        return f"ip link set {self.interface} txqueuelen {self.txqueuelen}"

    def estimated_throughput_gbps(self) -> float:
        """Rough estimate based on buffer sizes."""
        return min(self.rmem_max_bytes / (1024**3) * 8, 100.0)


@dataclass
class IRQAffinityConfig:
    """IRQ (interrupt) affinity configuration for NIC queues."""
    interface: str
    queue_count: int
    cpu_list: List[int]  # CPUs to spread IRQs across

    def get_queue_cpu_mapping(self) -> Dict[int, int]:
        """Assign each queue to a CPU in round-robin fashion."""
        mapping = {}
        for i in range(self.queue_count):
            mapping[i] = self.cpu_list[i % len(self.cpu_list)]
        return mapping

    def to_irq_balance_hint(self) -> str:
        cpu_mask = ",".join(str(c) for c in self.cpu_list)
        return f"IRQBALANCE_BANNED_CPUS={cpu_mask}"


@dataclass
class HugePagesConfig:
    """Huge pages configuration for low-latency memory access."""
    page_size_kb: int = 2048  # 2MB huge pages
    page_count: int = 1024

    @property
    def total_memory_mib(self) -> float:
        return (self.page_size_kb * self.page_count) / 1024

    def to_sysctl(self) -> Dict[str, str]:
        return {
            "vm.nr_hugepages": str(self.page_count),
            "vm.hugetlb_shm_group": "0",
        }

    def is_valid(self) -> bool:
        return self.page_size_kb in (2048, 1048576) and self.page_count > 0


class LatencyAnalyser:
    """Analyses and diagnoses latency sources in the Linux kernel stack."""

    def __init__(self, numa: NUMATopology):
        self.numa = numa
        self._measurements: List[Dict] = []

    def record_measurement(self, operation: str, latency_us: float,
                           cpu_id: int, numa_node: Optional[int] = None) -> None:
        self._measurements.append({
            "operation": operation,
            "latency_us": latency_us,
            "cpu_id": cpu_id,
            "numa_node": numa_node or self.numa.get_node_for_core(cpu_id),
            "is_local_numa": numa_node is None or
                             self.numa.is_local_access(cpu_id, numa_node)
        })

    def p50_latency_us(self, operation: Optional[str] = None) -> float:
        data = self._filter(operation)
        return self._percentile(data, 50)

    def p99_latency_us(self, operation: Optional[str] = None) -> float:
        data = self._filter(operation)
        return self._percentile(data, 99)

    def p999_latency_us(self, operation: Optional[str] = None) -> float:
        data = self._filter(operation)
        return self._percentile(data, 99.9)

    def _filter(self, operation: Optional[str]) -> List[float]:
        if operation:
            return [m["latency_us"] for m in self._measurements if m["operation"] == operation]
        return [m["latency_us"] for m in self._measurements]

    def _percentile(self, data: List[float], pct: float) -> float:
        if not data:
            return 0.0
        sorted_data = sorted(data)
        idx = int(len(sorted_data) * pct / 100)
        return sorted_data[min(idx, len(sorted_data) - 1)]

    def numa_penalty_ratio(self) -> float:
        """Ratio of remote vs local NUMA latency."""
        local = [m["latency_us"] for m in self._measurements if m["is_local_numa"]]
        remote = [m["latency_us"] for m in self._measurements if not m["is_local_numa"]]
        if not local or not remote:
            return 1.0
        local_avg = sum(local) / len(local)
        remote_avg = sum(remote) / len(remote)
        return remote_avg / local_avg if local_avg > 0 else 1.0

    def get_latency_report(self) -> Dict:
        return {
            "total_measurements": len(self._measurements),
            "p50_us": round(self.p50_latency_us(), 2),
            "p99_us": round(self.p99_latency_us(), 2),
            "p999_us": round(self.p999_latency_us(), 2),
            "numa_penalty_ratio": round(self.numa_penalty_ratio(), 3),
        }


class TuningProfileGenerator:
    """Generates Linux tuning profiles for different workload types."""

    @staticmethod
    def trading_latency_profile(interface: str, cores: List[int]) -> Dict:
        """Generate tuning profile optimised for trading latency."""
        net_config = NetworkTuningConfig(
            interface=interface,
            tcp_timestamps=False,  # Minimal TCP overhead
            txqueuelen=10000,
        )
        irq_config = IRQAffinityConfig(
            interface=interface,
            queue_count=len(cores),
            cpu_list=cores
        )
        hugepages = HugePagesConfig(page_count=2048)
        return {
            "profile": "trading-latency",
            "sysctl": {
                **net_config.to_sysctl_params(),
                **hugepages.to_sysctl(),
                "kernel.sched_min_granularity_ns": "10000000",
                "kernel.sched_wakeup_granularity_ns": "15000000",
                "vm.swappiness": "1",
            },
            "irq_mapping": irq_config.get_queue_cpu_mapping(),
            "hugepages_mib": hugepages.total_memory_mib,
        }

    @staticmethod
    def high_throughput_profile(interface: str) -> Dict:
        """Generate tuning profile for high-throughput batch workloads."""
        net_config = NetworkTuningConfig(
            interface=interface,
            rmem_max_bytes=268435456,  # 256 MiB
            wmem_max_bytes=268435456,
            netdev_max_backlog=500000,
        )
        return {
            "profile": "high-throughput",
            "sysctl": {
                **net_config.to_sysctl_params(),
                "net.ipv4.tcp_congestion_control": "bbr",
                "vm.swappiness": "10",
            },
            "estimated_throughput_gbps": net_config.estimated_throughput_gbps(),
        }
