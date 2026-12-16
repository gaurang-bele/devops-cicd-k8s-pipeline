# devops-cicd-k8s-pipeline

A minimal FastAPI web service wrapped in a fully automated CI/CD pipeline with **GitHub Actions**, **Docker**, **GitHub Container Registry (GHCR)**, and **Kubernetes (`kind`)** — including automated health verification and **`kubectl rollout undo` rollback** on bad deployments, with zero paid cloud infrastructure.

> **Core Philosophy:** The application is deliberately simple. **The pipeline is the project.**

---

## Architecture

```text
Developer ── git push (main) ──► GitHub Actions (.github/workflows/ci-cd.yml)
                                        │
          ┌─────────────────────────────┼──────────────────────────────┐
          ▼                             ▼                              ▼
   1. test (CI)                 2. build-push (CD)             3. deploy (CD + Verify)
   - ruff check .               - Login to GHCR                - Create ephemeral kind cluster
   - pytest -v                  - Build python:3.12-slim       - Seed :stable baseline (if exists)
                                - Build arg APP_VERSION=SHA    - Load & deploy :${{ github.sha }}
                                - Push :${{ github.sha }}      - kubectl rollout status (90s)
                                                               - Port-forward & verify /health + /version
                                                                       │
                                                          fail ────────┴──────── pass
                                                           ▼                      ▼
                                                 kubectl rollout undo     Tag & push :stable
                                                 Verify old SHA healthy   Pipeline Green
                                                 Fail job (flag commit)
```

Each job is gated with `needs:`: a lint or test failure stops the pipeline before building an image, and a build failure stops before deployment.

---

## Tech Stack

| Component | Technology | Purpose |
| :--- | :--- | :--- |
| **Web Service** | FastAPI + Uvicorn (Python 3.12) | Lightweight HTTP API (`/`, `/health`, `/version`) |
| **Linting & Tests** | `ruff`, `pytest`, `httpx` | Static checks and FastAPI `TestClient` suite |
| **Containerization** | Docker (`python:3.12-slim`) | Non-root (`appuser`) image tagged by Git commit SHA |
| **Registry** | GitHub Container Registry (`ghcr.io`) | Stores immutable `:<sha>` images and `:stable` baseline |
| **Orchestration** | Kubernetes (`kind` + `kubectl`) | Ephemeral real K8s cluster on `ubuntu-latest` runners |
| **CI/CD Engine** | GitHub Actions | Automated test, build/push, deploy, verify, and rollback |

---

## Repository Structure

```text
devops-cicd-k8s-pipeline/
├── .github/
│   └── workflows/
│       └── ci-cd.yml          # CI/CD pipeline (test -> build-push -> deploy)
├── app/
│   ├── __init__.py
│   └── main.py                # FastAPI endpoints: /, /health, /version
├── k8s/
│   ├── deployment.yaml        # RollingUpdate (maxUnavailable: 0, maxSurge: 1) + probes
│   └── service.yaml           # ClusterIP Service (port 80 -> targetPort 8000)
├── tests/
│   ├── __init__.py
│   └── test_app.py            # pytest suite using FastAPI TestClient
├── .dockerignore
├── .gitignore
├── Dockerfile                 # Multi-layer cached, non-root appuser container
├── prd.md                     # Product Requirements Document
├── README.md
├── requirements.txt           # Runtime dependencies
└── requirements-dev.txt       # Runtime + dev/test dependencies
```

---

## API Endpoints

- `GET /` — Returns `{"message": "devops-cicd-k8s-pipeline is running"}`
- `GET /health` — Returns `{"status": "ok"}` (used by Kubernetes readiness/liveness probes and post-deploy verification)
- `GET /version` — Returns `{"version": "<APP_VERSION>"}` (`"dev"` locally, `${{ github.sha }}` in CI builds)

---

## Local Development & Verification

### 1. Run Lint and Unit Tests

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install -r requirements-dev.txt
ruff check .
pytest -v
```

### 2. Build and Test the Container Locally

```bash
docker build --build-arg APP_VERSION=local-test -t devops-app:local .
docker run --rm -d --name devops-app-test -p 8000:8000 devops-app:local

curl -s http://localhost:8000/
curl -s http://localhost:8000/health
curl -s http://localhost:8000/version

docker stop devops-app-test
```

### 3. Test Kubernetes Manifests Locally with `kind`

```bash
kind create cluster --name devops-local --wait 60s
kind load docker-image devops-app:local --name devops-local

kubectl apply -f k8s/service.yaml
sed "s|ghcr.io/gaurang-bele/devops-cicd-k8s-pipeline:IMAGE_TAG|devops-app:local|g" k8s/deployment.yaml | kubectl apply -f -
kubectl rollout status deployment/devops-app --timeout=90s

kubectl port-forward svc/devops-app 8080:80 &
curl -sf http://127.0.0.1:8080/health
curl -sf http://127.0.0.1:8080/version

kind delete cluster --name devops-local
```

---

## Automated Rollback Design

Because every GitHub Actions `deploy` job creates a fresh, ephemeral `kind` cluster, Kubernetes has no prior `ReplicaSet` history unless a baseline is seeded first:

1. **Seed `:stable` baseline:** The `deploy` job checks if `ghcr.io/<owner>/devops-cicd-k8s-pipeline:stable` exists in GHCR. If present, it pulls `:stable`, loads it into `kind`, deploys it, and waits for `Ready`.
2. **Deploy candidate:** It pulls `:${{ github.sha }}`, loads it into `kind`, and updates `deployment/devops-app` (`RollingUpdate` with `maxUnavailable: 0` and `maxSurge: 1` keeps `:stable` pods serving while candidate pods start).
3. **Verify:** It waits for `kubectl rollout status --timeout=90s`, port-forwards `svc/devops-app`, and asserts `/health` returns `{"status": "ok"}` and `/version` matches `${{ github.sha }}`.
4. **Automatic rollback on failure:** If rollout times out or verification fails, the workflow prints pod diagnostics/logs, executes `kubectl rollout undo deployment/devops-app`, waits for rollback completion, verifies `/health` and `/version` are serving the prior `:stable` commit again, and exits non-zero so the bad commit is flagged red.
5. **Promote on success:** Only after all checks pass does the workflow tag and push `:${{ github.sha }}` as `:stable` in GHCR.

---

## Reproducing the Rollback Demo

Once you have at least one green run on `main` (which establishes the `:stable` image in GHCR):

1. Push a commit where the application fails its Kubernetes health check (for example, `GET /health` returns HTTP `500` in `app/main.py` while keeping `ruff` and `pytest` passing or adjusting the demo commit cleanly).
2. Observe GitHub Actions:
   - `test` and `build-push` succeed.
   - `deploy` seeds `:stable`, attempts to roll out `:${{ github.sha }}`, times out on `readinessProbe`, automatically runs `kubectl rollout undo deployment/devops-app`, verifies `/health` and `/version` serve the prior `:stable` SHA again, and marks the workflow run failed.
3. Revert the broken commit and push to `main` to restore a green pipeline and promote the clean commit.
