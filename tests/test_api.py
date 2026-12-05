"""HTTP 层：房态接口的契约、参数与错误码。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from space_status.api import create_app
from space_status.repository import InMemoryRepository

from conftest import AT_DATE, SITE, SiteBuilder


@pytest.fixture
def client():
    site = SiteBuilder()
    station = site.area(2, code="AREA-API")[0]
    site.leasing(station)
    # API 用真实「当前时间」判预留，夹具里的 NOW 是 2026-03-01，必须显式给未来时间
    site.reservation(
        station=site.area(1)[0], expires_at=datetime.now(timezone.utc) + timedelta(hours=24)
    )
    app = create_app(InMemoryRepository(site.snapshot()))
    with TestClient(app) as test_client:
        yield test_client


def test_space_status_endpoint_returns_aggregates(client):
    response = client.get(f"/api/v1/sites/{SITE}/space-status", params={"at_date": AT_DATE.isoformat()})
    assert response.status_code == 200
    body = response.json()
    assert body["site_id"] == str(SITE)
    assert body["at_date"] == "2026-03-01"
    assert body["counts"]["total_stations"] == 3
    assert body["counts"]["leased"] == 1
    assert body["counts"]["reserved"] == 1
    assert body["occupancy"]["numerator"] == 1
    assert body["occupancy"]["denominator"] == 3
    assert body["occupancy"]["rate_pct"] == 33.3
    assert body["stations"] is None  # 默认不下发明细
    assert body["duration_ms"] >= 0


def test_space_status_can_include_station_details(client):
    response = client.get(
        f"/api/v1/sites/{SITE}/space-status",
        params={"at_date": AT_DATE.isoformat(), "include_stations": "true"},
    )

    body = response.json()
    assert len(body["stations"]) == 3
    assert {s["status"] for s in body["stations"]} == {"leased", "reserved", "vacant"}


def test_space_status_defaults_to_today(client):
    response = client.get(f"/api/v1/sites/{SITE}/space-status")

    assert response.status_code == 200
    assert response.json()["at_date"] == date.today().isoformat()


def test_bad_at_date_is_rejected_by_framework(client):
    response = client.get(
        f"/api/v1/sites/{SITE}/space-status", params={"at_date": "2026-13-45"}
    )

    assert response.status_code == 422


def test_unknown_site_returns_404():
    app = create_app(InMemoryRepository(SiteBuilder().snapshot()))
    with TestClient(app) as test_client:
        response = test_client.get(f"/api/v1/sites/{SITE}/space-status")

    assert response.status_code == 404


def test_repository_not_configured_returns_503():
    app = create_app()
    with TestClient(app) as test_client:
        response = test_client.get(f"/api/v1/sites/{SITE}/space-status")

    assert response.status_code == 503


def test_healthz(client):
    assert client.get("/api/v1/healthz").json() == {"status": "ok"}


def test_dirty_data_returns_422():
    """起止日期倒挂的脏租约：接口报 422，而不是给出错误口径。"""
    site = SiteBuilder()
    station = site.area(1)[0]
    site.lease(AT_DATE, AT_DATE - timedelta(days=1), station=station)
    app = create_app(InMemoryRepository(site.snapshot()))

    with TestClient(app) as test_client:
        response = test_client.get(
            f"/api/v1/sites/{SITE}/space-status", params={"at_date": AT_DATE.isoformat()}
        )

    assert response.status_code == 422
    assert "起租" in response.json()["detail"]
