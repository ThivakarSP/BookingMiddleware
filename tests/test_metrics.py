import uuid

from prometheus_client.parser import text_string_to_metric_families
from test_api_v1_and_concurrency import isolated_client


def test_metrics_after_booking_and_cancellation(isolated_client):
    client, _ = isolated_client
    def scrape():
        response = client.get("/metrics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        return {family.name: family for family in text_string_to_metric_families(response.text)}

    def count(families, status):
        return sum(s.value for s in families["bookings"].samples if s.name == "bookings_total"
                   and s.labels["domain"] == "seat_booking" and s.labels["status"] == status)

    before = scrape()
    response = client.post("/api/v1/bookings", json={"domain": "seat_booking", "resource_id": "A-1"},
                           headers={"X-User-Id": str(uuid.uuid4())})
    assert response.status_code == 200
    booking_id = response.json()["id"]
    assert client.post(f"/api/v1/bookings/{booking_id}/cancel").status_code == 200
    after = scrape()
    assert {"http_requests", "http_request_duration_seconds", "bookings", "active_holds",
            "rate_limit_current", "rate_limit_rejections", "queue_depth", "queue_processed",
            "worker_utilization_percent", "fraud_evaluations", "anomaly_alerts"} <= after.keys()
    for status in ("pending", "cancelled"):
        assert count(after, status) == count(before, status) + 1
    assert any(s.name == "http_requests_total" and s.labels ==
               {"method": "POST", "route": "/api/v1/bookings/{booking_id}/cancel", "status_code": "200"}
               for s in after["http_requests"].samples)
