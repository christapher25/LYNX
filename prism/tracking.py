"""MLflow tracking for PRISM runs. If mlflow is not importable the run refuses: nothing here installs anything."""
from __future__ import annotations

import os


def require_mlflow():
    try:
        import mlflow
    except ImportError as e:
        raise RuntimeError("mlflow is not installed in this environment: PRISM runs log to MLflow and refuse without it. "
                           "Ask LEAD to install the owner-approved pinned mlflow; do not pip install it yourself.") from e
    return mlflow


class Tracker:
    """Thin wrapper: one MLflow run in a local file store."""

    def __init__(self, tracking_uri: str, experiment: str, run_name: str, params: dict):
        self.mlflow = require_mlflow()
        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")     # mlflow 3.x refuses a file store without this opt-in; the brief asks for a local file store
        self.mlflow.set_tracking_uri(tracking_uri)
        self.mlflow.set_experiment(experiment)
        self.run = self.mlflow.start_run(run_name=run_name)
        self.mlflow.log_params({k: str(v)[:250] for k, v in params.items()})

    def log(self, metrics: dict, step: int) -> None:
        self.mlflow.log_metrics({k: float(v) for k, v in metrics.items()}, step=step)

    def end(self, tags: dict | None = None) -> None:
        if tags:
            self.mlflow.set_tags({k: str(v) for k, v in tags.items()})
        self.mlflow.end_run()
