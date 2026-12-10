import os
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError
from app.core.rate_limiter import auth_rate_limiter
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.base import Base
from app.db.models import RefreshToken, User
from app.db.session import dispose_engines, get_session_factory
from app.main import create_app


class TestXLyticsV2Phase3Auth(unittest.TestCase):
    """Comprehensive authentication, refresh rotation, and two-user authorization tests."""

    def setUp(self) -> None:
        auth_rate_limiter.reset()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.temp_dir.name) / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        self.external_pg_url = os.getenv("TEST_DATABASE_URL", "").strip()
        self.db_path = Path(self.temp_dir.name) / "test_phase3.db"
        self.db_url = self.external_pg_url or f"sqlite:///{self.db_path}"

        self.settings = Settings(
            UPLOAD_DIR=self.upload_dir,
            MAX_UPLOAD_SIZE_MB=2,
            DATABASE_URL=self.db_url,
            STORAGE_BACKEND="local",
            REDIS_URL="",
            JWT_SECRET_KEY="test_phase3_super_secret_key_at_least_32_chars",
            JWT_ALGORITHM="HS256",
            ACCESS_TOKEN_EXPIRE_MINUTES=15,
            REFRESH_TOKEN_EXPIRE_DAYS=7,
            COOKIE_SECURE=False,
            AUTH_RATE_LIMIT_MAX_ATTEMPTS=10,
            AUTH_RATE_LIMIT_WINDOW_SECONDS=60,
            GROQ_API_KEY="gsk_test_key",
            GROQ_MODEL="openai/gpt-oss-20b",
        )

        self.session_factory = get_session_factory(self.settings)
        self.engine = self.session_factory.kw["bind"]

        if self.db_url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _enable_fk(dbapi_conn, _record):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)

        self.client = self._build_client()

    def tearDown(self) -> None:
        auth_rate_limiter.reset()
        Base.metadata.drop_all(bind=self.engine)
        dispose_engines()
        self.temp_dir.cleanup()

    def _build_client(self) -> TestClient:
        with patch("app.main.get_settings", return_value=self.settings):
            application = create_app()
        application.dependency_overrides[get_settings] = lambda: self.settings
        return TestClient(application)

    def _register_and_login(
        self, client: TestClient, email: str, name: str = "Test User", password: str = "StrongPass123!"
    ) -> dict:
        reg = client.post(
            "/api/auth/register",
            json={"full_name": name, "email": email, "password": password},
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        login = client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
        )
        self.assertEqual(login.status_code, 200, login.text)
        return login.json()

    def test_argon2_password_hashing_and_verification(self) -> None:
        hashed = hash_password("MySecretPass99!")
        self.assertTrue(hashed.startswith("$argon2id$"))
        self.assertTrue(verify_password("MySecretPass99!", hashed))
        self.assertFalse(verify_password("WrongPass", hashed))
        self.assertFalse(verify_password("anything", ""))
        self.assertFalse(verify_password("anything", "not_a_valid_argon2_hash"))

    def test_registration_validation_and_duplicate_rejection(self) -> None:
        ok = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Alice Analyst",
                "email": "  ALICE@Example.com ",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(ok.status_code, 201)
        body = ok.json()
        self.assertEqual(body["email"], "alice@example.com")
        self.assertNotIn("hashed_password", body)
        self.assertNotIn("password", body)

        dup = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Alice Two",
                "email": "alice@example.com",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(dup.status_code, 409)

        bad_email = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Bad Email",
                "email": "not-an-email",
                "password": "StrongPassword123",
            },
        )
        self.assertEqual(bad_email.status_code, 422)

        short_pw = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Short PW",
                "email": "short@example.com",
                "password": "123",
            },
        )
        self.assertEqual(short_pw.status_code, 422)

    def test_login_errors_and_inactive_user(self) -> None:
        self._register_and_login(self.client, "bob@example.com", "Bob")

        wrong_pw = self.client.post(
            "/api/auth/login",
            json={"email": "bob@example.com", "password": "WrongPassword"},
        )
        self.assertEqual(wrong_pw.status_code, 401)

        unknown = self.client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword"},
        )
        self.assertEqual(unknown.status_code, 401)
        # Ensure identical generic error message so emails cannot be enumerated
        self.assertEqual(wrong_pw.json()["detail"], unknown.json()["detail"])

        with self.session_factory() as db:
            user = db.execute(select(User).where(User.email == "bob@example.com")).scalar_one()
            user.is_active = False
            db.commit()

        inactive = self.client.post(
            "/api/auth/login",
            json={"email": "bob@example.com", "password": "StrongPass123!"},
        )
        self.assertEqual(inactive.status_code, 403)

    def test_jwt_validation_signature_expiry_and_type_separation(self) -> None:
        uid = uuid.uuid4()
        access_tok, _ = create_access_token(uid, self.settings)
        refresh_tok, _, _ = create_refresh_token(uid, uuid.uuid4(), uuid.uuid4(), self.settings)

        # Wrong type checks
        with self.assertRaises(AuthenticationError):
            decode_token(refresh_tok, "access", self.settings)
        with self.assertRaises(AuthenticationError):
            decode_token(access_tok, "refresh", self.settings)

        # Invalid signature
        other_settings = Settings(JWT_SECRET_KEY="completely_different_secret_key_123456")
        with self.assertRaises(AuthenticationError):
            decode_token(access_tok, "access", other_settings)

        # Expired access token
        expired_payload = {
            "sub": str(uid),
            "type": "access",
            "jti": str(uuid.uuid4()),
            "iat": int((datetime.now(timezone.utc) - timedelta(minutes=20)).timestamp()),
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
        }
        expired_tok = jwt.encode(
            expired_payload, self.settings.JWT_SECRET_KEY, algorithm="HS256"
        )
        me_resp = self.client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}
        )
        self.assertEqual(me_resp.status_code, 401)

        # Refresh token cannot be used as Bearer access token
        me_with_refresh = self.client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {refresh_tok}"}
        )
        self.assertEqual(me_with_refresh.status_code, 401)

    def test_refresh_rotation_reuse_detection_logout_and_restart(self) -> None:
        login_data = self._register_and_login(self.client, "rotate@example.com", "Rotate User")
        access1 = login_data["access_token"]
        refresh1 = self.client.cookies.get("refresh_token")
        self.assertIsNotNone(refresh1)

        me = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {access1}"})
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["email"], "rotate@example.com")

        # Rotate once -> issues refresh2 and revokes refresh1
        rot1 = self.client.post("/api/auth/refresh")
        self.assertEqual(rot1.status_code, 200)
        refresh2 = self.client.cookies.get("refresh_token")
        self.assertIsNotNone(refresh2)
        self.assertNotEqual(refresh1, refresh2)

        # Reuse detection: replaying revoked refresh1 revokes the entire token family (including refresh2!)
        self.client.cookies.clear()
        reuse = self.client.post("/api/auth/refresh", json={"refresh_token": refresh1})
        self.assertEqual(reuse.status_code, 401)

        after_reuse = self.client.post("/api/auth/refresh", json={"refresh_token": refresh2})
        self.assertEqual(after_reuse.status_code, 401)

        # Re-login, logout, and verify revocation persists across app restart
        self.client.cookies.clear()
        self.client.post(
            "/api/auth/login",
            json={"email": "rotate@example.com", "password": "StrongPass123!"},
        )
        refresh3 = self.client.cookies.get("refresh_token")
        out = self.client.post("/api/auth/logout")
        self.assertEqual(out.status_code, 200)

        restarted_client = self._build_client()
        post_logout_refresh = restarted_client.post(
            "/api/auth/refresh", json={"refresh_token": refresh3}
        )
        self.assertEqual(post_logout_refresh.status_code, 401)

    def test_two_user_isolation_and_public_demo_access(self) -> None:
        client_a = self._build_client()
        client_b = self._build_client()

        auth_a = self._register_and_login(client_a, "usera@example.com", "User A")
        auth_b = self._register_and_login(client_b, "userb@example.com", "User B")
        headers_a = {"Authorization": f"Bearer {auth_a['access_token']}"}
        headers_b = {"Authorization": f"Bearer {auth_b['access_token']}"}

        # Unauthenticated upload must fail (401)
        anon_client = self._build_client()
        csv_bytes = (
            "Date,Region,Sales,Profit\n"
            "2026-01-01,North,100,20\n"
            "2026-01-02,South,150,35\n"
            "2026-01-03,North,200,50\n"
            "2026-01-04,East,250,60\n"
            "2026-01-05,North,900,300\n"
        ).encode("utf-8")

        unauth_up = anon_client.post(
            "/upload", files={"file": ("private.csv", csv_bytes, "text/csv")}
        )
        self.assertEqual(unauth_up.status_code, 401)

        # User A uploads private dataset
        up_a = client_a.post(
            "/upload",
            files={"file": ("user_a_secret.csv", csv_bytes, "text/csv")},
            headers=headers_a,
        )
        self.assertEqual(up_a.status_code, 200)
        file_id_a = up_a.json()["file_id"]

        # User A can list, read, analyze, chat, export
        self.assertEqual(len(client_a.get("/api/datasets", headers=headers_a).json()["datasets"]), 1)
        self.assertEqual(client_a.get(f"/api/datasets/{file_id_a}", headers=headers_a).status_code, 200)
        self.assertEqual(client_a.get(f"/api/summary/{file_id_a}", headers=headers_a).status_code, 200)
        self.assertEqual(client_a.get(f"/api/quality/{file_id_a}", headers=headers_a).status_code, 200)
        self.assertEqual(client_a.get(f"/api/charts/{file_id_a}", headers=headers_a).status_code, 200)
        self.assertEqual(client_a.get(f"/api/insights/{file_id_a}", headers=headers_a).status_code, 200)
        self.assertEqual(client_a.get(f"/api/download-export/{file_id_a}", headers=headers_a).status_code, 200)

        with patch("app.services.llm_service.LLMService.ask_groq", return_value="User A private answer"):
            chat_a = client_a.post(
                "/api/chat",
                json={"file_id": file_id_a, "query": "How many rows?"},
                headers=headers_a,
            )
            self.assertEqual(chat_a.status_code, 200)

        hist_a = client_a.get(f"/api/chat/{file_id_a}/history", headers=headers_a)
        self.assertEqual(hist_a.status_code, 200)
        self.assertEqual(len(hist_a.json()["messages"]), 2)

        # User B CANNOT access ANY of User A's resources (all 403 Forbidden)
        self.assertEqual(len(client_b.get("/api/datasets", headers=headers_b).json()["datasets"]), 0)
        self.assertEqual(client_b.get(f"/api/datasets/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.get(f"/api/summary/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.get(f"/api/quality/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.get(f"/api/charts/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.get(f"/api/insights/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.get(f"/api/download-export/{file_id_a}", headers=headers_b).status_code, 403)
        self.assertEqual(
            client_b.post(
                "/api/chat",
                json={"file_id": file_id_a, "query": "Steal context"},
                headers=headers_b,
            ).status_code,
            403,
        )
        self.assertEqual(client_b.get(f"/api/chat/{file_id_a}/history", headers=headers_b).status_code, 403)
        self.assertEqual(client_b.delete(f"/api/datasets/{file_id_a}", headers=headers_b).status_code, 403)

        # Anonymous user also cannot read User A's private dataset (401)
        self.assertEqual(anon_client.get(f"/api/summary/{file_id_a}").status_code, 401)

        # Public demo dataset remains accessible anonymously
        demo_resp = anon_client.post("/api/demo-dataset/sales")
        self.assertEqual(demo_resp.status_code, 200)
        demo_id = demo_resp.json()["file_id"]
        self.assertEqual(anon_client.get(f"/api/summary/{demo_id}").status_code, 200)

        # User A can delete their own dataset
        del_a = client_a.delete(f"/api/datasets/{file_id_a}", headers=headers_a)
        self.assertEqual(del_a.status_code, 200)
        self.assertEqual(client_a.get(f"/api/summary/{file_id_a}", headers=headers_a).status_code, 404)

    def test_csrf_origin_check_and_auth_rate_limiting(self) -> None:
        self._register_and_login(self.client, "csrf@example.com", "CSRF User")
        bad_origin = self.client.post(
            "/api/auth/refresh",
            headers={"Origin": "https://evil-attacker.example"},
        )
        self.assertEqual(bad_origin.status_code, 403)

        # Trigger rate limiter (max 10 attempts)
        for _ in range(10):
            self.client.post(
                "/api/auth/login",
                json={"email": "csrf@example.com", "password": "wrong"},
            )
        limited = self.client.post(
            "/api/auth/login",
            json={"email": "csrf@example.com", "password": "wrong"},
        )
        self.assertEqual(limited.status_code, 429)


if __name__ == "__main__":
    unittest.main()
