import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from sqlalchemy import event

from app.core.config import Settings, get_settings
from app.core.rate_limiter import auth_rate_limiter
from app.db.base import Base
from app.db.session import dispose_engines, get_session_factory
from app.main import create_app


class TestXLyticsV2Phase1(unittest.TestCase):
    """End-to-end tests for the modular XLytics V2 FastAPI application."""

    def setUp(self) -> None:
        auth_rate_limiter.reset()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.temp_dir.name) / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(self.temp_dir.name) / "test_phase1.db"

        self.settings = Settings(
            UPLOAD_DIR=self.upload_dir,
            MAX_UPLOAD_SIZE_MB=1,
            DATABASE_URL=f"sqlite:///{self.db_path}",
            STORAGE_BACKEND="local",
            REDIS_URL="",
            JWT_SECRET_KEY="test_phase1_jwt_secret_key_for_unit_tests_only",
            GROQ_API_KEY="",
            GROQ_MODEL="llama-3.3-70b-versatile",
            OLLAMA_URL="http://localhost:11434",
            OLLAMA_MODEL="llama3.2",
        )

        session_factory = get_session_factory(self.settings)
        engine = session_factory.kw["bind"]

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(bind=engine)

        with patch("app.main.get_settings", return_value=self.settings):
            self.app = create_app()

        self.app.dependency_overrides[get_settings] = lambda: self.settings
        self.client = TestClient(self.app)

    def _auth_headers(self, email: str = "phase1@example.com") -> dict:
        self.client.post(
            "/api/auth/register",
            json={"full_name": "Phase One", "email": email, "password": "StrongPassword123"},
        )
        login_resp = self.client.post(
            "/api/auth/login",
            json={"email": email, "password": "StrongPassword123"},
        )
        token = login_resp.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def tearDown(self) -> None:
        dispose_engines()
        self.temp_dir.cleanup()

    def test_health_and_static_and_landing(self) -> None:
        with patch("app.services.llm_service.LLMService.is_ollama_running", return_value=False):
            resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["version"], "2.0.0")
        self.assertEqual(data["provider"], "No active provider")

        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn("XLYTICS", landing.text)
        self.assertIn("Your data. Clearer decisions.", landing.text)

        css = self.client.get("/static/css/styles.css")
        self.assertEqual(css.status_code, 200)

        js = self.client.get("/static/js/app.js")
        self.assertEqual(js.status_code, 200)

    def test_csv_upload_and_full_analytics_pipeline(self) -> None:
        csv_content = (
            "Date,Region,Sales,Profit\n"
            "2026-01-01,North,100,20\n"
            "2026-01-02,South,150,35\n"
            "2026-01-03,North,200,50\n"
            "2026-01-04,East,250,60\n"
            "2026-01-05,North,900,300\n"
        ).encode("utf-8")

        headers = self._auth_headers("csv@example.com")
        upload_resp = self.client.post(
            "/upload",
            files={"file": ("sample.csv", csv_content, "text/csv")},
            headers=headers,
        )
        self.assertEqual(upload_resp.status_code, 200)
        upload_data = upload_resp.json()
        file_id = upload_data["file_id"]
        self.assertEqual(upload_data["rows_count"], 5)
        self.assertEqual(upload_data["columns_count"], 4)

        dash_resp = self.client.get(f"/dashboard?file_id={file_id}")
        self.assertEqual(dash_resp.status_code, 200)
        self.assertIn(file_id, dash_resp.text)

        summary_resp = self.client.get(f"/api/summary/{file_id}", headers=headers)
        self.assertEqual(summary_resp.status_code, 200)
        self.assertEqual(summary_resp.json()["rows"], 5)

        quality_resp = self.client.get(f"/api/quality/{file_id}", headers=headers)
        self.assertEqual(quality_resp.status_code, 200)
        self.assertIn("quality_score", quality_resp.json())

        charts_resp = self.client.get(f"/api/charts/{file_id}", headers=headers)
        self.assertEqual(charts_resp.status_code, 200)
        charts = charts_resp.json()
        self.assertIn("numeric_distribution", charts)
        parsed_chart = json.loads(charts["numeric_distribution"])
        self.assertIn("data", parsed_chart)

        insights_resp = self.client.get(f"/api/insights/{file_id}", headers=headers)
        self.assertEqual(insights_resp.status_code, 200)
        self.assertGreaterEqual(len(insights_resp.json()["insights"]), 5)

        export_resp = self.client.get(f"/api/download-export/{file_id}", headers=headers)
        self.assertEqual(export_resp.status_code, 200)
        self.assertEqual(export_resp.json()["file_id"], file_id)

    def test_xlsx_upload_processing(self) -> None:
        df = pd.DataFrame(
            {
                "Category": ["A", "B", "A", "C", "A"],
                "Revenue": [100.0, 200.0, 150.0, 300.0, 120.0],
            }
        )
        buffer = io.BytesIO()
        df.to_excel(buffer, index=False, engine="openpyxl")
        buffer.seek(0)

        headers = self._auth_headers("xlsx@example.com")
        upload_resp = self.client.post(
            "/upload",
            files={
                "file": (
                    "sales.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            headers=headers,
        )
        self.assertEqual(upload_resp.status_code, 200)
        file_id = upload_resp.json()["file_id"]

        summary_resp = self.client.get(f"/api/summary/{file_id}", headers=headers)
        self.assertEqual(summary_resp.status_code, 200)
        self.assertEqual(summary_resp.json()["rows"], 5)
        self.assertEqual(summary_resp.json()["columns_count"], 2)

    def test_upload_validation_errors(self) -> None:
        headers = self._auth_headers("val@example.com")
        bad_ext = self.client.post(
            "/upload",
            files={"file": ("malware.exe", b"binary", "application/octet-stream")},
            headers=headers,
        )
        self.assertEqual(bad_ext.status_code, 400)

        empty_csv = self.client.post(
            "/upload",
            files={"file": ("empty.csv", b"col1,col2\n", "text/csv")},
            headers=headers,
        )
        self.assertEqual(empty_csv.status_code, 400)

        oversized = b"a,b\n" + (b"1,2\n" * 350000)
        too_large = self.client.post(
            "/upload",
            files={"file": ("big.csv", oversized, "text/csv")},
            headers=headers,
        )
        self.assertEqual(too_large.status_code, 413)

    def test_demo_datasets(self) -> None:
        list_resp = self.client.get("/api/demo-datasets")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(len(list_resp.json()["datasets"]), 3)

        load_resp = self.client.post("/api/demo-dataset/sales")
        self.assertEqual(load_resp.status_code, 200)
        file_id = load_resp.json()["file_id"]

        summary_resp = self.client.get(f"/api/summary/{file_id}")
        self.assertEqual(summary_resp.status_code, 200)

        missing_resp = self.client.post("/api/demo-dataset/unknown")
        self.assertEqual(missing_resp.status_code, 404)

    def test_chat_provider_selection_and_failure_handling(self) -> None:
        load_resp = self.client.post("/api/demo-dataset/sales")
        file_id = load_resp.json()["file_id"]

        # 1. No provider configured and Ollama offline -> 503
        with patch("app.services.llm_service.LLMService.is_ollama_running", return_value=False):
            prov_resp = self.client.get("/api/ai-provider")
            self.assertEqual(prov_resp.status_code, 200)
            self.assertEqual(prov_resp.json()["provider"], "No active provider")

            chat_fail = self.client.post(
                "/api/chat",
                json={"file_id": file_id, "query": "Summarize this dataset"},
            )
            self.assertEqual(chat_fail.status_code, 503)
            self.assertIn("No active LLM provider", chat_fail.json()["detail"])

        # 2. Groq configured -> uses Groq without pinging Ollama
        self.settings.GROQ_API_KEY = "gsk_test_mock_key"
        with patch("app.services.llm_service.LLMService.is_ollama_running") as mock_ollama, patch(
            "app.services.llm_service.LLMService.ask_groq",
            return_value="Mocked Groq summary answer.",
        ):
            prov_resp = self.client.get("/api/ai-provider")
            self.assertEqual(prov_resp.json()["provider"], "Groq (Llama 3.3 70B)")
            mock_ollama.assert_not_called()

            chat_ok = self.client.post(
                "/api/chat",
                json={"file_id": file_id, "query": "Summarize this dataset"},
            )
            self.assertEqual(chat_ok.status_code, 200)
            self.assertEqual(chat_ok.json()["answer"], "Mocked Groq summary answer.")
            self.assertEqual(chat_ok.json()["provider"], "Groq (Llama 3.3 70B)")

            legacy_ok = self.client.post(
                f"/api/query/{file_id}",
                json={"query": "Summarize this dataset"},
            )
            self.assertEqual(legacy_ok.status_code, 200)
            self.assertTrue(legacy_ok.json()["success"])
            self.assertEqual(legacy_ok.json()["summary"], "Mocked Groq summary answer.")


if __name__ == "__main__":
    unittest.main()
