from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_read_root() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "devops-cicd-k8s-pipeline is running"}


def test_health_check() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_read_version_default(monkeypatch) -> None:
    monkeypatch.delenv("APP_VERSION", raising=False)
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": "dev"}


def test_read_version_from_env(monkeypatch) -> None:
    monkeypatch.setenv("APP_VERSION", "abc1234")
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": "abc1234"}
