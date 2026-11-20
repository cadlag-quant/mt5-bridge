# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""Tests for the MT5 Bridge Supervisor management API (port 18813).

Note: These tests interact with the REAL supervisor. The restart test
will actually restart the bridge app process, so run with awareness.
"""

from __future__ import annotations

import httpx
import pytest


class TestSupervisorStatus:
    """GET /status — supervisor process status (unauthenticated)."""

    def test_status_returns_200(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            resp = supervisor_unauth_client.get("/status")
            assert resp.status_code == 200
        except httpx.ConnectError:
            pytest.skip("Supervisor not running on expected port")

    def test_status_schema(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            data = supervisor_unauth_client.get("/status").json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        required = [
            "supervisor_pid", "supervisor_uptime_seconds",
            "app_status", "restart_count", "last_error",
        ]
        for field in required:
            assert field in data, f"Missing status field: {field}"

    def test_status_supervisor_pid_positive(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            data = supervisor_unauth_client.get("/status").json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        assert data["supervisor_pid"] > 0

    def test_status_uptime_positive(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            data = supervisor_unauth_client.get("/status").json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        assert data["supervisor_uptime_seconds"] > 0

    def test_status_app_running(self, supervisor_unauth_client: httpx.Client, client: httpx.Client) -> None:
        try:
            data = supervisor_unauth_client.get("/status").json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        if data["app_status"] != "running":
            # Bridge may have been started independently (not via supervisor).
            # Verify the bridge is actually healthy before failing.
            try:
                health = client.get("/health")
                if health.status_code == 200:
                    pytest.skip(
                        f"Supervisor reports app_status={data['app_status']!r} "
                        "but bridge is healthy (started independently)"
                    )
            except httpx.ConnectError:
                pass
            pytest.fail(f"App status: {data['app_status']}")

    def test_status_app_pid_present(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            data = supervisor_unauth_client.get("/status").json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        if data["app_status"] == "running":
            assert data["app_pid"] is not None
            assert data["app_pid"] > 0

    def test_status_no_api_key_required(self, supervisor_unauth_client: httpx.Client) -> None:
        """Status endpoint must be accessible without API key."""
        try:
            resp = supervisor_unauth_client.get("/status")
            assert resp.status_code != 401
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")


class TestSupervisorAuth:
    """Authentication on supervisor mutating endpoints."""

    def test_restart_rejects_no_key(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            resp = supervisor_unauth_client.post("/restart")
            assert resp.status_code == 401
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

    def test_shutdown_rejects_no_key(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            resp = supervisor_unauth_client.post("/shutdown")
            assert resp.status_code == 401
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

    def test_restart_rejects_wrong_key(self, supervisor_url: str) -> None:
        try:
            with httpx.Client(
                base_url=supervisor_url,
                headers={"X-API-Key": "wrong-key"},
                timeout=10.0,
            ) as c:
                resp = c.post("/restart")
                assert resp.status_code == 401
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")


class TestSupervisorRestart:
    """POST /restart — restart the bridge app process.

    This test actually restarts the bridge. It's placed last in ordering
    to avoid disrupting other tests.
    """

    @pytest.mark.order("last")
    def test_restart_succeeds(self, supervisor_client: httpx.Client) -> None:
        """Restart the app and verify it comes back healthy."""
        try:
            resp = supervisor_client.post("/restart")
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok", f"Restart failed: {data.get('error', '')}"
        assert data.get("pid") is not None
        assert data["pid"] > 0

    @pytest.mark.order("last")
    def test_bridge_healthy_after_restart(
        self, supervisor_client: httpx.Client, bridge_url: str
    ) -> None:
        """After restart, the bridge /health should still work."""
        try:
            supervisor_client.post("/restart")
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        # Give the app a moment to stabilize
        import time
        time.sleep(3)

        resp = httpx.get(f"{bridge_url}/health", timeout=10.0)
        assert resp.status_code == 200
        data = resp.json()
        assert data["connected"] is True

    @pytest.mark.order("last")
    def test_restart_increments_count(self, supervisor_client: httpx.Client) -> None:
        """Restart count should increment after each restart."""
        try:
            status_before = supervisor_client.get(
                "/status",
            ).json()
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

        count_before = status_before["restart_count"]

        supervisor_client.post("/restart")

        import time
        time.sleep(3)

        status_after = httpx.get(
            f"{supervisor_client.base_url}/status",
            timeout=10.0,
        ).json()
        assert status_after["restart_count"] > count_before


class TestSupervisorDocs:
    """Supervisor OpenAPI docs."""

    def test_supervisor_docs_accessible(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            resp = supervisor_unauth_client.get("/docs")
            assert resp.status_code == 200
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")

    def test_supervisor_openapi_json(self, supervisor_unauth_client: httpx.Client) -> None:
        try:
            resp = supervisor_unauth_client.get("/openapi.json")
            assert resp.status_code == 200
            data = resp.json()
            assert "paths" in data
        except httpx.ConnectError:
            pytest.skip("Supervisor not running")
