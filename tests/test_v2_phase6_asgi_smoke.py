import unittest

import httpx

from app.main import app


class TestPhase6ASGISmoke(unittest.IsolatedAsyncioTestCase):
    async def test_health_endpoint_runs_through_asgi_transport(self) -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
