# Cubist SRE Platform POC

A high-performance trading infrastructure Site Reliability Engineering platform demonstrating:

- **Kubernetes SRE**: Multi-AZ EKS cluster management, SLO/error-budget tracking, HPA autoscaling
- **Full LGTM Observability**: Loki (logs), Grafana (dashboards), Tempo (traces), Mimir (metrics)
- **OpenTelemetry**: Distributed tracing auto-instrumentation across microservices
- **Automated Runbooks**: Incident detection → diagnosis → remediation automation
- **SLO Engineering**: Burn-rate alerting, error budget management, reliability reporting
- **Linux Performance**: CPU affinity, NUMA tuning, network latency optimisation configs
- **Chaos Engineering**: Fault injection scenarios for resilience validation

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Kubernetes Cluster (EKS)                  │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐  │
│  │  App Services │  │  Observability│  │  SRE Automation  │  │
│  │  (simulated) │  │  LGTM Stack  │  │  Runbook Engine  │  │
│  └──────────────┘  └──────────────┘  └──────────────────┘  │
└─────────────────────────────────────────────────────────────┘
         │                    │                    │
    Prometheus           OpenTelemetry          PagerDuty
    Alertmanager         Collector              (simulated)
```

## Repository Structure

```
POC_Project/
├── README.md
├── requirements.txt
├── sre/
│   ├── slo.py              # SLO/error-budget management
│   ├── alerting.py         # Prometheus alert rule management
│   ├── runbooks.py         # Automated runbook engine
│   ├── kubernetes_ops.py   # Kubernetes SRE operations
│   ├── observability.py    # LGTM stack management
│   └── linux_perf.py       # Linux performance tuning utilities
├── k8s/
│   ├── deployment.yaml     # Sample Kubernetes deployment
│   ├── hpa.yaml            # Horizontal Pod Autoscaler
│   ├── pdb.yaml            # Pod Disruption Budget
│   └── prometheus-rules.yaml  # SLO burn-rate alert rules
└── tests/
    ├── test_slo.py
    ├── test_alerting.py
    ├── test_runbooks.py
    ├── test_kubernetes_ops.py
    ├── test_observability.py
    └── test_linux_perf.py
```

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v --tb=short
```

## Key SRE Concepts Demonstrated

1. **SLO Burn Rate Alerting**: Multi-window burn-rate rules (1h/6h windows) for fast vs slow burns
2. **Error Budget Management**: Real-time error budget consumption tracking and alerting
3. **Automated Incident Response**: Runbook automation triggered by Prometheus alerts
4. **Kubernetes Reliability**: HPA, PDB, topology spread constraints for high availability
5. **Observability as Code**: LGTM stack configuration as Kubernetes manifests
6. **Linux Perf Tuning**: CPU affinity, IRQ balancing, network buffer tuning for low-latency workloads

## GitHub

[https://github.com/ramagopalb/cubist-sre-platform-poc](https://github.com/ramagopalb/cubist-sre-platform-poc)
