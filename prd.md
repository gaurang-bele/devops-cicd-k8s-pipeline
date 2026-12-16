# Product Requirements Document (PRD): CI/CD Pipeline with Docker & Kubernetes

- **Project Name:** `devops-cicd-k8s-pipeline`
- **Repository:** `https://github.com/gaurang-bele/devops-cicd-k8s-pipeline.git`
- **Status:** Stage 0 — PRD & Repository Initialization

---

## 1. Goal & Scope

Build a minimal Python web service and a fully automated CI/CD pipeline around it. Every `git push` to GitHub will automatically lint and test the code, package it into a container image, push it to a container registry, deploy it to a real Kubernetes cluster, verify application health, and **automatically roll back** if the new version fails health checks — with zero manual steps and zero paid cloud infrastructure.

> **Core Philosophy:** The application is deliberately simple. **The pipeline is the project.**

### Non-Goals
- No cloud infrastructure provisioning (no Terraform, AWS, GCP, or Azure accounts)
- No database or persistent storage
- No frontend UI
- No production traffic or domain/TLS setup
- No observability stack (Prometheus/Grafana) in the initial build (keep scope tight; add later only as optional extras)

---

## 2. System Architecture

```text
Developer ── git push ──► GitHub Repo (main)
                               │
                     GitHub Actions Workflow
         ┌─────────────────────┼──────────────────────┐
         ▼                     ▼                      ▼
  1. test (CI)          2. build-push (CD)     3. deploy (CD + Verify)
  - ruff check          - Login to GHCR        - Create kind cluster
  - pytest                (GITHUB_TOKEN)       - Deploy :stable baseline (if exists)
                        - Build Docker image   - Deploy :${{ github.sha }}
                        - Tag = git SHA        - kubectl rollout status
                        - Push to GHCR         - Port-forward + curl /health & /version
                                                      │
                                         fail ────────┴──────── pass
                                          ▼                      ▼
                                kubectl rollout undo     Promote :${{ github.sha }} ─► :stable
                                curl /health & /version  Pipeline Green
                                (confirm old SHA is up)
                                Fail job to flag bad commit
```

**Gating rule:** Each job depends on the previous one (`needs:`). A failing lint/test stops the pipeline before any image is built; a failing build stops before deployment.

---

## 3. Tech Stack & Rationale

| Tool | Role | Why |
| :--- | :--- | :--- |
| **FastAPI + Uvicorn** | Web service & ASGI server | Lightweight, fast, familiar Python stack |
| **pytest** (+ `httpx`) | Automated unit/API testing | Standard Python test runner with FastAPI `TestClient` |
| **ruff** | Linting & static checks | Single fast command replacing flake8/isort/pycodestyle |
| **Docker** | Container packaging | Standard OCI image builds with layer caching |
| **GitHub Actions** | CI/CD orchestrator | Free for public repos; core automation engine |
| **GHCR (`ghcr.io`)** | Container registry | Built into GitHub (`GITHUB_TOKEN`), free, replaces AWS ECR |
| **Kubernetes (`kind`)** | Ephemeral K8s cluster | Runs a real multi-component K8s cluster inside Docker on the runner |
| **`kubectl`** | Cluster deployment & rollback | Industry-standard Kubernetes CLI |
| **Ubuntu (`ubuntu-latest`)** | CI runner OS | Standard Linux target matching production DevOps environments |

---

## 4. Component Specifications

### 4.1 Application (`app/main.py`)
A lightweight FastAPI service listening on port `8000`:
- `GET /` → Returns a JSON welcome message (e.g., `{"message": "devops-cicd-k8s-pipeline is running"}`).
- `GET /health` → Returns `{"status": "ok"}` with HTTP `200`. Used by Kubernetes probes and post-deploy verification.
- `GET /version` → Reads `APP_VERSION` from environment variables (defaulting to `"dev"` locally, set to the Git SHA in container builds) and returns `{"version": "<git-sha>"}` to prove which exact commit is serving traffic.

### 4.2 Tests (`tests/test_app.py`)
`pytest` suite using FastAPI's `TestClient` verifying:
- `GET /` returns `200` and expected welcome payload
- `GET /health` returns `200` and `{"status": "ok"}`
- `GET /version` returns `200` and the configured `APP_VERSION` value

### 4.3 Container Image (`Dockerfile`)
- Base image: `python:3.12-slim`
- Accepts `ARG APP_VERSION=dev` and exports `ENV APP_VERSION=${APP_VERSION}`
- Copies `requirements.txt` and installs dependencies **before** copying `app/` so Docker layer caching avoids reinstalling packages on code-only changes
- Creates and switches to a **non-root user** (`appuser`) before `CMD`
- Exposes port `8000` and starts `uvicorn app.main:app --host 0.0.0.0 --port 8000`

### 4.4 Kubernetes Manifests (`k8s/`)
- **`k8s/deployment.yaml`**:
  - `replicas: 2` (enables zero-downtime rolling updates)
  - `strategy`: `RollingUpdate` with `maxUnavailable: 0` and `maxSurge: 1` (new pods must become Ready before old pods are terminated)
  - `readinessProbe`: HTTP `GET /health` on port `8000` (controls traffic routing and blocks `rollout status` if unhealthy)
  - `livenessProbe`: HTTP `GET /health` on port `8000` (restarts stuck/crashed containers)
  - `resources`: explicit CPU and memory `requests` and `limits`
  - Image placeholder/reference updated dynamically per commit SHA during deployment
- **`k8s/service.yaml`**:
  - `ClusterIP` Service targeting app pods on port `80` → `targetPort: 8000`

### 4.5 CI/CD Workflow (`.github/workflows/ci-cd.yml`)
Minimal permissions at workflow level:
```yaml
permissions:
  contents: read
  packages: write
```
Three sequential jobs on `ubuntu-latest`:
1. **`test`**: Checkout repo, set up Python 3.12, install `requirements.txt` (and dev tools `ruff`, `pytest`, `httpx`), run `ruff check .` and `pytest`.
2. **`build-push`** (`needs: test`): Log in to `ghcr.io` with `GITHUB_TOKEN`, build image with `--build-arg APP_VERSION=${{ github.sha }}`, tag with `ghcr.io/${{ github.repository }}:${{ github.sha }}`, and push to GHCR.
3. **`deploy`** (`needs: build-push`): Spin up a `kind` cluster, seed the `:stable` baseline (if present), apply `k8s/service.yaml` and `k8s/deployment.yaml` with the new SHA image, wait for `kubectl rollout status` (with timeout), port-forward and `curl /health` + `/version`. On failure, run `kubectl rollout undo`, verify `:stable` is healthy again, and fail the job. On success, re-tag `:${{ github.sha }}` as `:stable` in GHCR.

---

## 5. Rollback Design

Because every GitHub Actions `deploy` job creates a fresh, empty `kind` cluster, Kubernetes has no prior `ReplicaSet` revision history unless we establish one first.

**Chosen Strategy: GHCR `:stable` Tag Baseline**
1. **Seed baseline:** At the start of `deploy`, check if `ghcr.io/<owner>/devops-cicd-k8s-pipeline:stable` exists in GHCR. If it does, deploy `:stable` first and wait for it to reach `Ready`.
2. **Deploy candidate:** Update the Deployment image to `ghcr.io/<owner>/devops-cicd-k8s-pipeline:${{ github.sha }}` and wait for `kubectl rollout status --timeout=90s`.
3. **Verify:** Port-forward the Service and run `curl -sf` against `/health` and `/version` (asserting `/version` matches `${{ github.sha }}`).
4. **On failure:**
   - Execute `kubectl rollout undo deployment/devops-app`
   - Wait for rollback `rollout status` to complete
   - Curl `/health` and `/version` to confirm the previous `:stable` version is healthy and serving again
   - Exit non-zero so the bad commit is clearly flagged red in GitHub Actions while proving automated recovery
5. **On success:**
   - Tag the newly verified `:${{ github.sha }}` image as `:stable` and push `:stable` to GHCR so future runs roll back to this latest known-good version.

**Rollback Demo Plan (Stage 4):**
Push a deliberately broken commit (e.g., `/health` returning HTTP `500` while unit tests still pass or in a controlled demo commit) to trigger `build-push` → `deploy` failure → automatic `kubectl rollout undo` → confirmed recovery in Actions logs, captured for `README.md`.

---

## 6. Security Basics

- **No secrets in Git:** Authenticate to GHCR exclusively via GitHub Actions' ephemeral `GITHUB_TOKEN`.
- **Least privilege:** Workflow `permissions` restricted to `contents: read` and `packages: write`.
- **Non-root container:** Application runs as unprivileged `appuser` inside `python:3.12-slim`.
- **Deferred hardening (Post-Stage 4 / Optional Extra):** Add a free **Trivy** container vulnerability scan step in `build-push` after the core minimal pipeline is working.

---

## 7. Target Repository Structure

```text
devops-cicd-k8s-pipeline/
├── .github/
│   └── workflows/
│       └── ci-cd.yml
├── app/
│   ├── __init__.py
│   └── main.py
├── k8s/
│   ├── deployment.yaml
│   └── service.yaml
├── tests/
│   ├── __init__.py
│   └── test_app.py
├── .dockerignore
├── .gitignore
├── Dockerfile
├── prd.md
├── README.md
└── requirements.txt
```

---

## 8. Stage-Wise Build & Push Plan

Every stage is verified before committing and pushing to `https://github.com/gaurang-bele/devops-cicd-k8s-pipeline.git`:

| Stage | Deliverables | Verification Gate | Git Milestone |
| :--- | :--- | :--- | :--- |
| **Stage 0** | `prd.md`, `.gitignore`, Git repo & remote setup | Clean repo structure | Push initial PRD to `main` |
| **Stage 1** | `app/main.py`, `tests/test_app.py`, `requirements.txt`, `Dockerfile`, `.dockerignore` | `ruff check .`, `pytest`, local `docker build` & `docker run` + `curl /`, `/health`, `/version` | Push containerized app |
| **Stage 2** | `.github/workflows/ci-cd.yml` (`test` + `build-push` jobs) | GitHub Actions passes `test` and pushes SHA-tagged image to GHCR (set GHCR package public if needed) | Push CI + GHCR build |
| **Stage 3** | `k8s/deployment.yaml`, `k8s/service.yaml` | Local `kind` cluster manual deploy, `kubectl rollout status`, `curl /health`, manual `kubectl rollout undo` test | Push verified K8s manifests |
| **Stage 4** | Automated `deploy` + `:stable` baseline + rollback in `ci-cd.yml`, broken-commit rollback demo, `README.md` with architecture diagram & demo evidence | Green run on good commit, rollback recovery run on broken commit, clean `README.md` | Final push & demo complete |
| **Extras (Later)** | Trivy image scan in `build-push`, optional badges | Trivy scan passes/reports cleanly | Optional follow-up push |

---

## 9. Success Criteria

- [ ] Pushing a valid commit passes `test`, `build-push`, and `deploy`, with `/version` returning the exact commit SHA.
- [ ] Pushing a failing test or lint error stops the pipeline at Stage 1 (`test`) before building any Docker image.
- [ ] Pushing an unhealthy app triggers automatic `kubectl rollout undo` in `deploy` and verifies the `:stable` version is serving again.
- [ ] A third party can follow `README.md` to understand and reproduce the setup from scratch.

---

## 10. Known Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **GHCR package defaults to private** | `ImagePullBackOff` in `kind` cluster | Set GHCR package visibility to **Public** after first Stage 2 push (or configure `imagePullSecret`) |
| **Readiness probe timing** | Premature rollout timeout or missed failures | Set sensible `initialDelaySeconds`, `periodSeconds`, and `failureThreshold` in `deployment.yaml` and test locally in Stage 3 |
| **Scope creep** | Delays core pipeline completion | Keep Stage 1–4 minimal; defer Trivy/Prometheus/Grafana until core pipeline passes |
