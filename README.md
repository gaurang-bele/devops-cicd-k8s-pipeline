# devops-cicd-k8s-pipeline

[![CI/CD Pipeline](https://github.com/gaurang-bele/devops-cicd-k8s-pipeline/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/gaurang-bele/devops-cicd-k8s-pipeline/actions/workflows/ci-cd.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![Kubernetes](https://img.shields.io/badge/Kubernetes-kind-326CE5?logo=kubernetes&logoColor=white)
![Trivy](https://img.shields.io/badge/Security-Trivy-1904DA?logo=aquasecurity&logoColor=white)

A minimal FastAPI web service wrapped in a production-style CI/CD pipeline using **GitHub Actions**, **Docker**, **GitHub Container Registry (GHCR)**, **Trivy**, and **Kubernetes (`kind`)** — featuring automated post-deploy health verification and **`kubectl rollout undo` rollback** on unhealthy releases, with zero paid cloud infrastructure.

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
                                - Trivy scan (HIGH/CRITICAL)   - Port-forward & verify /health + /version
                                                                       │
                                                          fail ────────┴──────── pass
                                                           ▼                      ▼
                                                 kubectl rollout undo     Tag & push :stable
                                                 Verify old SHA healthy   Pipeline Green
                                                 Fail job (flag commit)
```

### Pipeline Stages & Gating

| Stage | Job | Trigger / Gate | What It Verifies |
| :--- | :--- | :--- | :--- |
| **1. CI** | `test` | Every `push` and `pull_request` on `main` | `ruff check .` static linting + `pytest -v` FastAPI endpoint suite |
| **2. CD Build & Scan** | `build-push` | `needs: test` (non-PR events only) | Builds non-root image with `APP_VERSION=${{ github.sha }}`, pushes to GHCR, and runs Trivy scan |
| **3. CD Deploy & Verify** | `deploy` | `needs: build-push` (non-PR events only) | Creates `kind` cluster, seeds `:stable`, rolls out candidate, checks `/health` + `/version`, rolls back on failure, or promotes `:stable` |

---

## Engineering & Security Highlights

- **Zero-Downtime Rolling Updates:** `k8s/deployment.yaml` runs `replicas: 2` with `maxUnavailable: 0` and `maxSurge: 1`, ensuring existing `:stable` pods keep serving if a new pod fails readiness checks.
- **Health & Version Verification:** Kubernetes `readinessProbe` and `livenessProbe` hit `GET /health`, while the `deploy` job port-forwards `svc/devops-app` and asserts `GET /version` returns the exact `${{ github.sha }}`.
- **Immutable SHA + `:stable` Baseline:** Every build is tagged immutably by commit SHA (`:<sha>`), while `:stable` is updated only after Kubernetes rollout and HTTP checks pass.
- **Least-Privilege CI & Non-Root Runtime:**
  - Workflow permissions are scoped to `contents: read` and `packages: write` using ephemeral `GITHUB_TOKEN`.
  - Container runs as unprivileged `appuser` inside `python:3.12-slim` with layer-ordered `Dockerfile` caching.
  - Every pushed image is scanned with **Trivy** (`aquasecurity/trivy-action@v0.36.0`) for fixable `HIGH` and `CRITICAL` OS/library vulnerabilities.

---

## Tech Stack

| Component | Technology | Role |
| :--- | :--- | :--- |
| **Web Service** | FastAPI + Uvicorn (Python 3.12) | Lightweight HTTP API (`/`, `/health`, `/version`) |
| **Linting & Tests** | `ruff`, `pytest`, `httpx` | Static checks and FastAPI `TestClient` suite |
| **Containerization** | Docker (`python:3.12-slim`) | Non-root (`appuser`) OCI image tagged by Git SHA |
| **Vulnerability Scan** | Trivy (`aquasecurity/trivy-action`) | Reports fixable `HIGH`/`CRITICAL` CVEs per build |
| **Registry** | GitHub Container Registry (`ghcr.io`) | Stores `:<sha>` builds and `:stable` baseline |
| **Orchestration** | Kubernetes (`kind` + `kubectl`) | Ephemeral real K8s cluster on `ubuntu-latest` |
| **CI/CD Engine** | GitHub Actions | Automated test, build/push, scan, deploy, and rollback |

---

## Repository Structure

```text
devops-cicd-k8s-pipeline/
├── .github/
│   └── workflows/
│       └── ci-cd.yml          # CI/CD pipeline (test -> build-push + Trivy -> deploy)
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
├── Dockerfile                 # Layer-cached, non-root appuser container
├── prd.md                     # Product Requirements Document
├── README.md
├── requirements.txt           # Runtime dependencies
└── requirements-dev.txt       # Runtime + dev/test dependencies
```

---

## API Endpoints

| Endpoint | Method | Example Response | Purpose |
| :--- | :--- | :--- | :--- |
| `/` | `GET` | `{"message": "devops-cicd-k8s-pipeline is running"}` | Service welcome endpoint |
| `/health` | `GET` | `{"status": "ok"}` | Kubernetes readiness/liveness probes & CI health check |
| `/version` | `GET` | `{"version": "dev"}` | Returns `APP_VERSION` (`"dev"` locally, Git SHA in CI builds) |

---

## Local Development & Verification

### 1. Lint & Unit Tests

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install -r requirements-dev.txt
ruff check .
pytest -v
```

### 2. Container Build & Smoke Test

```bash
docker build --build-arg APP_VERSION=local-test -t devops-app:local .
docker run --rm -d --name devops-app-test -p 8000:8000 devops-app:local

curl -s http://localhost:8000/
curl -s http://localhost:8000/health
curl -s http://localhost:8000/version

docker stop devops-app-test
```

### 3. Local Kubernetes Test with `kind`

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

## Automated Rollback Design & Demo

Because every GitHub Actions `deploy` job provisions a fresh, ephemeral `kind` cluster, Kubernetes has no prior `ReplicaSet` history unless a baseline is seeded first:

1. **Seed `:stable` baseline:** The `deploy` job checks if `ghcr.io/<owner>/devops-cicd-k8s-pipeline:stable` exists in GHCR. If found, it pulls `:stable`, loads it into `kind`, deploys it, and waits for `Ready`.
2. **Deploy candidate:** It pulls `:${{ github.sha }}`, loads it into `kind`, and updates `deployment/devops-app` (`maxUnavailable: 0` keeps `:stable` pods alive while candidate pods roll out).
3. **Verify:** It waits for `kubectl rollout status --timeout=90s`, port-forwards `svc/devops-app`, and asserts `/health` returns `{"status": "ok"}` and `/version` matches `${{ github.sha }}`.
4. **Automatic rollback on failure:** If rollout times out or verification fails, the workflow prints pod diagnostics/logs, executes `kubectl rollout undo deployment/devops-app`, waits for rollback completion, verifies `/health` and `/version` are serving the prior `:stable` commit again, and exits non-zero to flag the bad commit red.
5. **Promote on success:** Only after all checks pass does the workflow tag and push `:${{ github.sha }}` as `:stable` in GHCR.

### Verified Rollback Demo in Git History

- Commit [`9773273`](https://github.com/gaurang-bele/devops-cicd-k8s-pipeline/commit/9773273) simulated a Kubernetes-only `/health` failure (`HTTP 500` when `KUBERNETES_SERVICE_HOST` is set) so `test` and `build-push` passed while `deploy` failed readiness probes and automatically rolled back to `:stable`.
- Commit [`78a50c9`](https://github.com/gaurang-bele/devops-cicd-k8s-pipeline/commit/78a50c9) cleanly reverted the demo change and restored a green pipeline.

---

## Notes & Troubleshooting

- **GHCR package visibility:** The pipeline authenticates to GHCR via `GITHUB_TOKEN`, so CI pulls work even when the package is private. If you want to `docker pull` the image outside GitHub Actions without logging in, set the GHCR package visibility to **Public** under your GitHub profile/package settings.
