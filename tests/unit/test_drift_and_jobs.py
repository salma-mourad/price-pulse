import numpy as np

from pricepulse.api.jobs import JobStore
from pricepulse.monitoring.drift import DriftDetector, population_stability_index


def reference(prices):
    log = np.log1p(prices)
    edges = np.quantile(log, np.linspace(0, 1, 11))
    edges[0], edges[-1] = -np.inf, np.inf
    counts, _ = np.histogram(log, bins=edges)
    return {"log_price_bin_edges": list(edges), "log_price_bin_shares": list(counts / counts.sum()),
            "field_completeness": {"price": 0.95, "name": 1.0}, "rejection_rate": 0.05}


def test_psi_identical_is_zero():
    assert population_stability_index([0.5, 0.5], [0.5, 0.5]) == 0


def test_stable_vs_drift():
    rng = np.random.default_rng(0)
    base = rng.lognormal(3, 1, 5000)
    detector = DriftDetector(reference(base))
    assert detector.compare(list(rng.lognormal(3, 1, 3000)), {"price": 0.94}, 0.06).status == "stable"
    report = detector.compare(list(rng.lognormal(5, 1, 3000)), {"price": 0.40}, 0.30)
    assert report.status == "drift" and len(report.alerts) == 3


def test_job_store():
    store = JobStore()
    ok, ko = store.create(), store.create()
    store.run(ok, lambda: {"price": 1})
    store.run(ko, lambda: 1 / 0)
    assert store.get(ok)["status"] == "done" and store.get(ok)["result"] == {"price": 1}
    assert store.get(ko)["status"] == "failed" and "ZeroDivisionError" in store.get(ko)["error"]
    assert store.get("missing") is None
