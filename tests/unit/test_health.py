from fastapi.testclient import TestClient

from throughline import __version__
from throughline.api.app import app


def test_health_reports_version() -> None:
    res = TestClient(app).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "version": __version__}
