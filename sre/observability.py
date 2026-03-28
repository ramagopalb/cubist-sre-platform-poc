"""
LGTM observability stack management: Loki, Grafana, Tempo, Mimir, and OpenTelemetry.
"""
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from enum import Enum
from datetime import datetime


class ObservabilityComponent(Enum):
    LOKI = "loki"
    GRAFANA = "grafana"
    TEMPO = "tempo"
    MIMIR = "mimir"
    OTEL_COLLECTOR = "otel-collector"
    PROMETHEUS = "prometheus"
    SENTRY = "sentry"


class HealthStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"


@dataclass
class ComponentHealth:
    component: ObservabilityComponent
    status: HealthStatus
    version: str = ""
    latency_ms: float = 0.0
    error_message: str = ""
    last_checked: datetime = field(default_factory=datetime.utcnow)

    @property
    def is_operational(self) -> bool:
        return self.status == HealthStatus.HEALTHY

    def to_dict(self) -> Dict:
        return {
            "component": self.component.value,
            "status": self.status.value,
            "version": self.version,
            "latency_ms": self.latency_ms,
            "operational": self.is_operational,
            "last_checked": self.last_checked.isoformat(),
        }


@dataclass
class LogQuery:
    """Represents a LogQL query to Loki."""
    query: str
    start_time: str
    end_time: str
    limit: int = 100
    direction: str = "backward"

    def is_valid(self) -> bool:
        return bool(self.query and self.start_time and self.end_time and self.limit > 0)


@dataclass
class LogEntry:
    timestamp: str
    stream: Dict[str, str]
    message: str
    level: str = "info"

    @property
    def is_error(self) -> bool:
        return self.level.lower() in ("error", "fatal", "critical")

    @property
    def is_warning(self) -> bool:
        return self.level.lower() == "warning"


@dataclass
class TraceSpan:
    trace_id: str
    span_id: str
    operation_name: str
    service_name: str
    start_time_us: int
    duration_us: int
    status: str = "OK"
    tags: Dict[str, str] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        return self.duration_us / 1000.0

    @property
    def is_error(self) -> bool:
        return self.status.upper() == "ERROR"


@dataclass
class MetricSeries:
    """A time-series metric from Mimir/Prometheus."""
    metric_name: str
    labels: Dict[str, str]
    values: List[tuple]  # list of (timestamp, value) tuples

    @property
    def latest_value(self) -> Optional[float]:
        if not self.values:
            return None
        return self.values[-1][1]

    @property
    def sample_count(self) -> int:
        return len(self.values)


class LokiClient:
    """Simulated Loki log aggregation client."""

    def __init__(self, endpoint: str = "http://loki:3100"):
        self.endpoint = endpoint
        self._log_store: List[LogEntry] = []

    def ingest_log(self, entry: LogEntry) -> bool:
        self._log_store.append(entry)
        return True

    def query(self, logql: LogQuery) -> List[LogEntry]:
        if not logql.is_valid():
            raise ValueError("Invalid LogQL query")
        # Filter logs by level if query contains level selector
        results = list(self._log_store)
        if "error" in logql.query.lower():
            results = [e for e in results if e.is_error]
        return results[:logql.limit]

    def count_errors(self, window_minutes: int = 5) -> int:
        return sum(1 for e in self._log_store if e.is_error)

    def get_error_rate(self) -> float:
        if not self._log_store:
            return 0.0
        return self.count_errors() / len(self._log_store)

    @property
    def total_logs(self) -> int:
        return len(self._log_store)


class TempoClient:
    """Simulated Tempo distributed tracing client."""

    def __init__(self, endpoint: str = "http://tempo:3200"):
        self.endpoint = endpoint
        self._traces: Dict[str, List[TraceSpan]] = {}

    def record_span(self, span: TraceSpan) -> None:
        if span.trace_id not in self._traces:
            self._traces[span.trace_id] = []
        self._traces[span.trace_id].append(span)

    def get_trace(self, trace_id: str) -> List[TraceSpan]:
        return self._traces.get(trace_id, [])

    def get_trace_duration_ms(self, trace_id: str) -> float:
        spans = self.get_trace(trace_id)
        if not spans:
            return 0.0
        start = min(s.start_time_us for s in spans)
        end = max(s.start_time_us + s.duration_us for s in spans)
        return (end - start) / 1000.0

    def list_trace_ids(self) -> List[str]:
        return list(self._traces.keys())

    def find_error_traces(self) -> List[str]:
        return [
            tid for tid, spans in self._traces.items()
            if any(s.is_error for s in spans)
        ]

    def p99_duration_ms(self) -> float:
        if not self._traces:
            return 0.0
        durations = sorted(
            self.get_trace_duration_ms(tid) for tid in self._traces
        )
        if not durations:
            return 0.0
        idx = int(len(durations) * 0.99)
        return durations[min(idx, len(durations) - 1)]


class MimirClient:
    """Simulated Mimir long-term metrics storage client."""

    def __init__(self, endpoint: str = "http://mimir:9009"):
        self.endpoint = endpoint
        self._series: Dict[str, MetricSeries] = {}

    def write_series(self, series: MetricSeries) -> None:
        key = f"{series.metric_name}_{str(sorted(series.labels.items()))}"
        self._series[key] = series

    def query_range(self, metric_name: str, labels: Dict[str, str]) -> Optional[MetricSeries]:
        key = f"{metric_name}_{str(sorted(labels.items()))}"
        return self._series.get(key)

    def list_metrics(self) -> List[str]:
        return list({s.metric_name for s in self._series.values()})

    def get_latest_value(self, metric_name: str, labels: Dict[str, str]) -> Optional[float]:
        series = self.query_range(metric_name, labels)
        return series.latest_value if series else None

    @property
    def series_count(self) -> int:
        return len(self._series)


class OTelCollector:
    """Simulated OpenTelemetry collector configuration and routing."""

    def __init__(self):
        self._pipelines: Dict[str, Dict] = {}
        self._received_count = 0
        self._exported_count = 0

    def add_pipeline(self, name: str, receivers: List[str],
                     processors: List[str], exporters: List[str]) -> None:
        self._pipelines[name] = {
            "receivers": receivers,
            "processors": processors,
            "exporters": exporters,
        }

    def get_pipeline(self, name: str) -> Optional[Dict]:
        return self._pipelines.get(name)

    def list_pipelines(self) -> List[str]:
        return list(self._pipelines.keys())

    def process_telemetry(self, count: int = 1) -> Dict:
        self._received_count += count
        # Simulate 1% drop rate
        exported = int(count * 0.99)
        self._exported_count += exported
        return {"received": count, "exported": exported, "dropped": count - exported}

    @property
    def total_received(self) -> int:
        return self._received_count

    @property
    def export_success_rate(self) -> float:
        if self._received_count == 0:
            return 1.0
        return self._exported_count / self._received_count


class ObservabilityStackManager:
    """Manages the full LGTM + OTel observability stack."""

    def __init__(self):
        self.loki = LokiClient()
        self.tempo = TempoClient()
        self.mimir = MimirClient()
        self.otel = OTelCollector()
        self._component_health: Dict[ObservabilityComponent, ComponentHealth] = {}

    def set_component_health(self, health: ComponentHealth) -> None:
        self._component_health[health.component] = health

    def get_component_health(self, component: ObservabilityComponent) -> Optional[ComponentHealth]:
        return self._component_health.get(component)

    def get_stack_health(self) -> Dict[str, Any]:
        statuses = {
            c.value: h.status.value
            for c, h in self._component_health.items()
        }
        all_healthy = all(
            h.is_operational for h in self._component_health.values()
        )
        return {
            "all_healthy": all_healthy,
            "components": statuses,
            "component_count": len(self._component_health),
        }

    def correlate_incident(self, trace_id: str) -> Dict:
        """Correlate logs, traces, and metrics for an incident."""
        spans = self.tempo.get_trace(trace_id)
        error_logs = [e for e in self.loki._log_store if e.is_error]
        return {
            "trace_id": trace_id,
            "span_count": len(spans),
            "error_spans": sum(1 for s in spans if s.is_error),
            "correlated_error_logs": len(error_logs),
            "total_duration_ms": self.tempo.get_trace_duration_ms(trace_id),
        }
