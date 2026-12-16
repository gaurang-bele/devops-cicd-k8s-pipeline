import os

from fastapi import FastAPI

app = FastAPI(title="devops-cicd-k8s-pipeline")


@app.get("/")
def read_root() -> dict[str, str]:
    """Return a basic welcome message."""
    return {"message": "devops-cicd-k8s-pipeline is running"}


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return service health status for Kubernetes probes and CI checks."""
    return {"status": "ok"}


@app.get("/version")
def read_version() -> dict[str, str]:
    """Return the running application version (Git SHA in container builds)."""
    return {"version": os.getenv("APP_VERSION", "dev")}
