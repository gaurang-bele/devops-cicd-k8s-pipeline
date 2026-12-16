import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(title="devops-cicd-k8s-pipeline")


@app.get("/")
def read_root() -> dict[str, str]:
    """Return a basic welcome message."""
    return {"message": "devops-cicd-k8s-pipeline is running"}


@app.get("/health")
def health_check() -> dict[str, str] | JSONResponse:
    """Return service health status for Kubernetes probes and CI checks."""
    # Rollback demo: fail only inside Kubernetes pods while unit tests stay green.
    if os.getenv("KUBERNETES_SERVICE_HOST"):
        return JSONResponse(status_code=500, content={"status": "unhealthy"})
    return {"status": "ok"}


@app.get("/version")
def read_version() -> dict[str, str]:
    """Return the running application version (Git SHA in container builds)."""
    return {"version": os.getenv("APP_VERSION", "dev")}
