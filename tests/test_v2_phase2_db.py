import io
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseConfigurationError, DatabaseOperationError
from app.core.rate_limiter import auth_rate_limiter
from app.db.base import Base
from app.db.models import ChatMessage, Dataset, DatasetProfile, User
from app.db.session import dispose_engines, get_db, get_session_factory
from app.main import create_app


class TestXLyticsV2Phase2Database(unittest.TestCase):
    """Tests for SQLAlchemy 2.0 ORM, constraints, Alembic migrations, and DB persistence."""

    def setUp(self) -> None:
        auth_rate_limiter.reset()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_dir = Path(self.temp_dir.name) / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        # Use TEST_DATABASE_URL (PostgreSQL) if provided; otherwise isolated SQLite test DB.
        self.external_pg_url = os.getenv("TEST_DATABASE_URL", "").strip()
        self.db_path = Path(self.temp_dir.name) / "test_phase2.db"
        self.db_url = self.external_pg_url or f"sqlite:///{self.db_path}"

        self.settings = Settings(
            UPLOAD_DIR=self.upload_dir,
            MAX_UPLOAD_SIZE_MB=2,
            DATABASE_URL=self.db_url,
            STORAGE_BACKEND="local",
            REDIS_URL="",
            JWT_SECRET_KEY="test_phase2_jwt_secret_key_for_unit_tests_only",
            GROQ_API_KEY="gsk_test_key",
            GROQ_MODEL="llama-3.3-70b-versatile",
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

    def tearDown(self) -> None:
        Base.metadata.drop_all(bind=self.engine)
        dispose_engines()
        self.temp_dir.cleanup()

    def test_database_url_normalization_and_missing_config(self) -> None:
        s1 = Settings(DATABASE_URL="postgres://user:pass@db.supabase.co:5432/postgres")
        self.assertTrue(s1.sqlalchemy_database_url.startswith("postgresql+psycopg://"))

        s2 = Settings(DATABASE_URL="postgresql://user:pass@localhost:5432/xlytics")
        self.assertTrue(s2.sqlalchemy_database_url.startswith("postgresql+psycopg://"))

        s_empty = Settings(DATABASE_URL="")
        with self.assertRaises(DatabaseConfigurationError):
            get_session_factory(s_empty)

    def test_postgresql_ddl_compilation_uses_uuid_and_jsonb(self) -> None:
        pg_dialect = postgresql.dialect()
        profile_ddl = str(CreateTable(DatasetProfile.__table__).compile(dialect=pg_dialect))
        self.assertIn("JSONB", profile_ddl.upper())
        self.assertIn("UUID", profile_ddl.upper())

        dataset_ddl = str(CreateTable(Dataset.__table__).compile(dialect=pg_dialect))
        self.assertIn("UUID", dataset_ddl.upper())
        self.assertIn("REFERENCES users (id) ON DELETE SET NULL", dataset_ddl)

    def test_orm_models_constraints_and_cascades(self) -> None:
        with self.session_factory() as db:
            user = User(
                email="analyst@xlytics.dev",
                full_name="Test Analyst",
                hashed_password="placeholder_hash",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            self.assertIsNotNone(user.created_at)

            # Duplicate email must fail
            dup_user = User(
                email="analyst@xlytics.dev",
                full_name="Dup",
                hashed_password="placeholder_hash",
            )
            db.add(dup_user)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            dataset = Dataset(
                owner_id=user.id,
                filename=f"{uuid.uuid4()}.csv",
                original_filename="sales.csv",
                file_type="csv",
                file_size=512,
                storage_path="/tmp/sales.csv",
                status="ready",
                rows_count=10,
                columns_count=3,
            )
            db.add(dataset)
            db.commit()

            profile = DatasetProfile(
                dataset_id=dataset.id,
                summary={"rows": 10},
                data_quality={"quality_score": 95.0},
            )
            db.add(profile)
            db.commit()

            # Unique dataset_id constraint on DatasetProfile
            dup_profile = DatasetProfile(dataset_id=dataset.id, summary={"rows": 10})
            db.add(dup_profile)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            # Foreign key: DatasetProfile cannot reference nonexistent dataset
            orphan_profile = DatasetProfile(dataset_id=uuid.uuid4(), summary={})
            db.add(orphan_profile)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            # ChatMessage valid + invalid role check constraint
            msg = ChatMessage(
                dataset_id=dataset.id,
                user_id=user.id,
                role="user",
                content="What is the average sales?",
            )
            db.add(msg)
            db.commit()

            bad_msg = ChatMessage(
                dataset_id=dataset.id,
                role="invalid_role",
                content="Nope",
            )
            db.add(bad_msg)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            # Deleting Dataset cascades to DatasetProfile and ChatMessage
            db.delete(dataset)
            db.commit()
            self.assertIsNone(
                db.execute(select(DatasetProfile)).scalar_one_or_none()
            )
            self.assertIsNone(
                db.execute(select(ChatMessage)).scalar_one_or_none()
            )

    def test_get_db_dependency_rollback_on_error(self) -> None:
        gen = get_db(self.settings)
        db = next(gen)
        user = User(
            email="rollback@xlytics.dev",
            full_name="Rollback",
            hashed_password="hash",
        )
        db.add(user)
        # Simulate SQLAlchemyError inside route -> should rollback & raise DatabaseOperationError
        from sqlalchemy.exc import OperationalError

        with self.assertRaises(DatabaseOperationError):
            gen.throw(OperationalError("SELECT 1", {}, Exception("connection lost")))

        with self.session_factory() as verify_db:
            found = verify_db.execute(
                select(User).where(User.email == "rollback@xlytics.dev")
            ).scalar_one_or_none()
            self.assertIsNone(found)

    def test_alembic_upgrade_downgrade_and_offline_postgres_sql(self) -> None:
        # 1. Offline PostgreSQL SQL generation check
        sql_buf = io.StringIO()
        offline_cfg = Config("alembic.ini", stdout=sql_buf)
        offline_cfg.set_main_option(
            "sqlalchemy.url",
            "postgresql+psycopg://user:pass@localhost:5432/xlytics",
        )
        command.upgrade(offline_cfg, "head", sql=True)
        pg_sql = sql_buf.getvalue()
        self.assertIn("CREATE TABLE users", pg_sql)
        self.assertIn("CREATE TABLE datasets", pg_sql)
        self.assertIn("CREATE TABLE dataset_profiles", pg_sql)
        self.assertIn("CREATE TABLE chat_messages", pg_sql)
        self.assertIn("JSONB", pg_sql)

        # 2. Online upgrade -> downgrade -> upgrade on isolated migration DB
        mig_db_path = Path(self.temp_dir.name) / "test_alembic.db"
        mig_url = self.external_pg_url or f"sqlite:///{mig_db_path}"
        alembic_cfg = Config("alembic.ini", stdout=io.StringIO())
        alembic_cfg.set_main_option("sqlalchemy.url", mig_url.replace("%", "%%"))

        if self.external_pg_url:
            Base.metadata.drop_all(bind=self.engine)
            command.downgrade(alembic_cfg, "base")

        command.upgrade(alembic_cfg, "head")
        mig_factory = get_session_factory(Settings(DATABASE_URL=mig_url))
        mig_engine = mig_factory.kw["bind"]
        inspector = inspect(mig_engine)
        tables = set(inspector.get_table_names())
        self.assertTrue(
            {"users", "datasets", "dataset_profiles", "chat_messages"}.issubset(tables)
        )

        command.downgrade(alembic_cfg, "base")
        inspector = inspect(mig_engine)
        self.assertNotIn("datasets", set(inspector.get_table_names()))

        command.upgrade(alembic_cfg, "head")

    def test_api_persists_dataset_profile_and_chat_messages(self) -> None:
        with patch("app.main.get_settings", return_value=self.settings):
            application = create_app()
        application.dependency_overrides[get_settings] = lambda: self.settings
        client = TestClient(application)

        csv_bytes = (
            "Date,Region,Sales,Profit\n"
            "2026-01-01,North,100,20\n"
            "2026-01-02,South,150,35\n"
            "2026-01-03,North,200,50\n"
            "2026-01-04,East,250,60\n"
            "2026-01-05,North,900,300\n"
        ).encode("utf-8")

        client.post(
            "/api/auth/register",
            json={
                "full_name": "DB Tester",
                "email": "dbtester@example.com",
                "password": "StrongPassword123",
            },
        )
        login_resp = client.post(
            "/api/auth/login",
            json={"email": "dbtester@example.com", "password": "StrongPassword123"},
        )
        headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        up_resp = client.post(
            "/upload",
            files={"file": ("orders.csv", csv_bytes, "text/csv")},
            headers=headers,
        )
        self.assertEqual(up_resp.status_code, 200)
        file_id = up_resp.json()["file_id"]
        dataset_uuid = uuid.UUID(file_id)

        # Verify Dataset and llm_context persisted in DB
        with self.session_factory() as db:
            ds = db.get(Dataset, dataset_uuid)
            self.assertIsNotNone(ds)
            self.assertEqual(ds.original_filename, "orders.csv")
            self.assertEqual(ds.rows_count, 5)
            prof = db.execute(
                select(DatasetProfile).where(DatasetProfile.dataset_id == dataset_uuid)
            ).scalar_one_or_none()
            self.assertIsNotNone(prof)
            self.assertIsNotNone(prof.llm_context)

        # Compute & persist summary, quality, charts, insights
        self.assertEqual(client.get(f"/api/summary/{file_id}", headers=headers).status_code, 200)
        self.assertEqual(client.get(f"/api/quality/{file_id}", headers=headers).status_code, 200)
        self.assertEqual(client.get(f"/api/charts/{file_id}", headers=headers).status_code, 200)
        self.assertEqual(client.get(f"/api/insights/{file_id}", headers=headers).status_code, 200)

        # Remove disk file to prove subsequent reads come from persisted DatasetProfile in DB!
        with self.session_factory() as db:
            ds = db.get(Dataset, dataset_uuid)
            if os.path.exists(ds.storage_path):
                os.remove(ds.storage_path)

        cached_summary = client.get(f"/api/summary/{file_id}", headers=headers)
        self.assertEqual(cached_summary.status_code, 200)
        self.assertEqual(cached_summary.json()["rows"], 5)

        # Chat persists user + assistant messages in chat_messages
        with patch(
            "app.services.llm_service.LLMService.ask_groq",
            return_value="Total rows is 5.",
        ):
            chat_resp = client.post(
                "/api/chat",
                json={"file_id": file_id, "query": "How many rows?"},
                headers=headers,
            )
            self.assertEqual(chat_resp.status_code, 200)

        with self.session_factory() as db:
            msgs = (
                db.execute(
                    select(ChatMessage)
                    .where(ChatMessage.dataset_id == dataset_uuid)
                    .order_by(ChatMessage.created_at)
                )
                .scalars()
                .all()
            )
            self.assertEqual(len(msgs), 2)
            self.assertEqual([m.role for m in msgs], ["user", "assistant"])
            self.assertEqual(msgs[0].content, "How many rows?")
            self.assertEqual(msgs[1].content, "Total rows is 5.")

    def test_database_outage_returns_503(self) -> None:
        bad_settings = Settings(
            UPLOAD_DIR=self.upload_dir,
            DATABASE_URL="",
        )
        with patch("app.main.get_settings", return_value=bad_settings):
            application = create_app()
        application.dependency_overrides[get_settings] = lambda: bad_settings
        client = TestClient(application)

        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["database"], "unconfigured")

        demo_resp = client.post("/api/demo-dataset/sales")
        self.assertEqual(demo_resp.status_code, 503)


if __name__ == "__main__":
    unittest.main()
