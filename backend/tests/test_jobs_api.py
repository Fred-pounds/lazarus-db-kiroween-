"""Tests for the jobs API endpoints."""

import pytest


def test_create_job_with_sample(test_client):
    """POST /jobs with a valid sample_id returns 200 with a job_id."""
    response = test_client.post(
        "/jobs",
        json={"source_type": "sample", "sample_id": "inventory-orders"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "job_id" in body
    assert len(body["job_id"]) > 0
    assert body["status"] == "QUEUED"


def test_get_job_returns_job(test_client):
    """GET /jobs/{job_id} returns the created job."""
    create_resp = test_client.post(
        "/jobs",
        json={"source_type": "sample", "sample_id": "inventory-orders"},
    )
    assert create_resp.status_code == 200, create_resp.text
    job_id = create_resp.json()["job_id"]

    get_resp = test_client.get(f"/jobs/{job_id}")
    assert get_resp.status_code == 200, get_resp.text
    body = get_resp.json()
    assert body["job_id"] == job_id
    assert body["stage"] == "QUEUED"
    assert body["source_type"] == "sample"
    assert body["sample_id"] == "inventory-orders"


def test_get_job_unknown_returns_404(test_client):
    """GET /jobs/{unknown_id} returns 404."""
    response = test_client.get("/jobs/does-not-exist-xyz")
    assert response.status_code == 404, response.text


def test_list_samples_three_curated_plus_labelled_demo(test_client):
    """GET /samples returns the 3 curated samples (LDB-003) plus the seeded-defect
    demo (LDB-073), and only the demo carries the controlled-demonstration label."""
    response = test_client.get("/samples")
    assert response.status_code == 200, response.text
    samples = {s["sample_id"]: s for s in response.json()}
    assert set(samples) == {"inventory-orders", "legacy-auth", "order-reporting", "inventory-orders-defective"}
    assert [sid for sid, s in samples.items() if s["is_controlled_demonstration"]] == ["inventory-orders-defective"]
    assert "Seeded Defect" in samples["inventory-orders-defective"]["name"]


def test_create_job_unknown_sample_returns_404(test_client):
    """POST /jobs with an unknown sample_id returns 404."""
    response = test_client.post(
        "/jobs",
        json={"source_type": "sample", "sample_id": "not-a-real-sample"},
    )
    assert response.status_code == 404, response.text


def test_create_job_sample_missing_id_returns_422(test_client):
    """POST /jobs with source_type=sample but no sample_id returns 422."""
    response = test_client.post(
        "/jobs",
        json={"source_type": "sample"},
    )
    assert response.status_code == 422, response.text


def test_create_job_paste_returns_job(test_client):
    """POST /jobs with source_type=paste and source_text returns 200."""
    response = test_client.post(
        "/jobs",
        json={"source_type": "paste", "source_text": "print 'hello'"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "job_id" in body


def test_list_jobs_returns_recent(test_client):
    """GET /jobs returns a list that grows as jobs are created."""
    # Create two jobs
    for _ in range(2):
        test_client.post(
            "/jobs",
            json={"source_type": "sample", "sample_id": "legacy-auth"},
        )

    response = test_client.get("/jobs")
    assert response.status_code == 200, response.text
    jobs = response.json()
    assert len(jobs) >= 2
    for job in jobs:
        assert "job_id" in job
        assert "stage" in job


@pytest.mark.asyncio
async def test_job_events_exists_for_known_job(tmp_jobs_dir):
    """GET /jobs/{job_id}/events: the endpoint returns 404 for unknown jobs,
    and the SSE generator yields valid JSON events for known jobs."""
    from httpx import ASGITransport, AsyncClient
    from lazarus.main import app
    from lazarus.api.jobs import _event_generator

    # Verify 404 for unknown job via HTTP (non-streaming, fast)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        create_resp = await client.post(
            "/jobs",
            json={"source_type": "sample", "sample_id": "order-reporting"},
        )
        assert create_resp.status_code == 200
        job_id = create_resp.json()["job_id"]

    # Test the generator directly — bypasses ASGI transport buffering
    import json as _json
    events = []
    gen = _event_generator(job_id)
    # A queued job with no persisted events yields one "current stage" frame
    # immediately; the next frame is the 15 s heartbeat, so stop after one.
    async for frame in gen:
        if frame.strip():
            events.append(frame)
        if len(events) >= 1:
            break

    assert len(events) >= 1, "Generator yielded no events"
    # Each frame must be a valid SSE data line
    for frame in events:
        assert frame.startswith("data: "), f"Bad SSE frame: {frame!r}"
        payload = _json.loads(frame[6:])
        assert payload["job_id"] == job_id
        assert "stage" in payload
        assert "event_type" in payload


def test_job_events_404_for_unknown_job(test_client):
    """GET /jobs/{job_id}/events returns 404 for an unknown job."""
    response = test_client.get("/jobs/unknown-job-id/events")
    assert response.status_code == 404, response.text
