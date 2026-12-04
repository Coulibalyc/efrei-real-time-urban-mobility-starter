import pytest
import requests

from frontend import api_client as c


def test_build_params_defaults_and_all():
    assert c.build_params() == {}
    assert c.build_params(10, 20, 5, 30, "disponibles", "dott_ebike") == {
        "min_battery": 10, "max_battery": 20, "min_range_km": 5, "max_range_km": 30,
        "available": "true", "vehicle_type": "dott_ebike"}
    assert c.build_params(availability="indisponibles") == {"available": "false"}


class FakeResponse:
    def __init__(self, payload, error=None):
        self.payload, self.error = payload, error

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        return self.payload


def test_get_ok(monkeypatch):
    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen["url"] = url
        return FakeResponse({"ok": True})

    monkeypatch.setattr(c.requests, "get", fake_get)
    assert c.get("/api/kpis", base_url="http://api:8000/") == {"ok": True}
    assert seen["url"] == "http://api:8000/api/kpis"


def test_get_error(monkeypatch):
    monkeypatch.setattr(c.requests, "get", lambda *a, **k: FakeResponse(
        None, requests.HTTPError("500")))
    with pytest.raises(c.APIError):
        c.get("/api/kpis")


def test_colors_and_popup():
    assert c.battery_color("critical") == "#d62728"
    assert c.battery_color(None) == c.BATTERY_COLORS["unknown"]
    html = c.popup_html({"bike_id": "a", "battery_pct": 12, "range_km": None,
                         "is_reserved": True})
    assert "<b>a</b>" in html and "12 %" in html and "n/d" in html and "réservé" in html
    assert "désactivé" in c.popup_html({"is_disabled": True})
    assert "disponible" in c.popup_html({})
