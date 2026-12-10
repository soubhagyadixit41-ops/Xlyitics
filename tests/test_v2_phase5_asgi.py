import io
import os
import unittest
import uuid

import httpx
from sqlalchemy import select

from app.core.config import get_settings
from app.core.redis_client import close_redis_clients
from app.db.models.dataset import Dataset
from app.db.session import dispose_engines, get_session_factory
from app.main import app
from app.services.storage_service import StorageService


class TestPhase5AuthenticatedASGI(unittest.IsolatedAsyncioTestCase):
    """Authenticated Phase 5 flow without Starlette's synchronous TestClient portal."""

    async def asyncTearDown(self) -> None:
        close_redis_clients()
        dispose_engines()

    async def test_authenticated_supabase_upload_isolation_analytics_and_delete(self) -> None:
        settings = get_settings()
        if os.getenv("XLytics_LIVE_SUPABASE_TESTS", "").lower() not in {"1", "true", "yes"}:
            self.skipTest("Live Supabase endpoint tests require XLytics_LIVE_SUPABASE_TESTS=1")
        self.assertEqual(settings.STORAGE_BACKEND.lower(), "supabase")
        storage = StorageService(settings)
        self.assertTrue(storage.verify_private_bucket())

        suffix = uuid.uuid4().hex
        email_a = f"phase5-asgi-a-{suffix}@example.com"
        email_b = f"phase5-asgi-b-{suffix}@example.com"
        password = "Phase5StrongPass123!"
        dataset_id = None
        object_path = None

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            try:
                register_a = await client.post(
                    "/api/auth/register",
                    json={"full_name": "Phase Five Owner", "email": email_a, "password": password},
                )
                self.assertEqual(register_a.status_code, 201)
                login_a = await client.post(
                    "/api/auth/login", json={"email": email_a, "password": password}
                )
                self.assertEqual(login_a.status_code, 200)
                token_a = login_a.json()["access_token"]
                headers_a = {"Authorization": f"Bearer {token_a}"}

                self.assertEqual((await client.get("/api/auth/me", headers=headers_a)).status_code, 200)

                register_b = await client.post(
                    "/api/auth/register",
                    json={"full_name": "Phase Five Viewer", "email": email_b, "password": password},
                )
                self.assertEqual(register_b.status_code, 201)
                login_b = await client.post(
                    "/api/auth/login", json={"email": email_b, "password": password}
                )
                self.assertEqual(login_b.status_code, 200)
                headers_b = {"Authorization": f"Bearer {login_b.json()['access_token']}"}

                csv = b"customer_id,revenue\n1,42\n2,58\n"
                upload = await client.post(
                    "/upload",
                    files={"file": ("phase5-live.csv", io.BytesIO(csv), "text/csv")},
                    headers=headers_a,
                )
                self.assertEqual(upload.status_code, 200, upload.text)
                dataset_id = upload.json()["file_id"]

                factory = get_session_factory(settings)
                with factory() as db:
                    dataset = db.execute(select(Dataset).where(Dataset.id == uuid.UUID(dataset_id))).scalar_one()
                    self.assertEqual(dataset.storage_backend, "supabase")
                    object_path = dataset.storage_object_path
                    self.assertTrue(object_path.startswith(f"users/{register_a.json()['id']}/datasets/"))

                self.assertEqual((await client.get(f"/api/summary/{dataset_id}", headers=headers_a)).status_code, 200)
                self.assertEqual((await client.get(f"/api/summary/{dataset_id}")).status_code, 401)
                self.assertEqual((await client.get(f"/api/summary/{dataset_id}", headers=headers_b)).status_code, 403)
                self.assertEqual((await client.get(f"/api/summary/not-a-uuid", headers=headers_a)).status_code, 400)

                deleted = await client.delete(f"/api/datasets/{dataset_id}", headers=headers_a)
                self.assertEqual(deleted.status_code, 200)
                self.assertEqual((await client.delete(f"/api/datasets/{dataset_id}", headers=headers_a)).status_code, 404)
                with self.assertRaises(Exception):
                    storage._supabase_request("GET", object_path)
            finally:
                if object_path:
                    try:
                        storage.delete(object_path, "supabase")
                    except Exception:
                        pass
                if dataset_id:
                    factory = get_session_factory(settings)
                    with factory() as db:
                        dataset = db.get(Dataset, uuid.UUID(dataset_id))
                        if dataset is not None:
                            db.delete(dataset)
                            db.commit()


if __name__ == "__main__":
    unittest.main()
