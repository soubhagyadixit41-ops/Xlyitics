import tempfile
import unittest
from pathlib import Path

from app.core.config import Settings
from app.services.storage_service import StorageService


class TestXLyticsV2Phase5Storage(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings = Settings(
            UPLOAD_DIR=Path(self.temp_dir.name) / "uploads",
            STORAGE_BACKEND="local",
        )
        self.storage = StorageService(self.settings)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_private_object_path_sanitizes_filename(self) -> None:
        path = self.storage.object_path("user-1", "dataset-1", "../../private sales data.csv")
        self.assertEqual(path, "users/user-1/datasets/dataset-1/private_sales_data.csv")
        self.assertNotIn("..", path)

    def test_local_upload_download_and_delete(self) -> None:
        object_path = self.storage.object_path("user-1", "dataset-1", "sales.csv")
        stored_path = self.storage.put_bytes(object_path, b"a,b\n1,2\n", "text/csv")
        self.assertTrue(Path(stored_path).exists())

        class DatasetFixture:
            storage_backend = "local"
            storage_path = ""
            storage_object_path = None
            original_filename = "sales.csv"

        fixture = DatasetFixture()
        fixture.storage_path = stored_path

        materialized, cleanup = self.storage.materialize(fixture)
        self.assertEqual(Path(materialized).read_bytes(), b"a,b\n1,2\n")
        self.assertIsNone(cleanup)
        self.storage.delete(stored_path, "local")
        self.assertFalse(Path(stored_path).exists())

    def test_supabase_configuration_requires_backend_credentials(self) -> None:
        with self.assertRaises(Exception):
            StorageService(
                Settings(
                    STORAGE_BACKEND="supabase",
                    SUPABASE_URL="",
                    SUPABASE_SERVICE_ROLE_KEY="",
                )
            )


if __name__ == "__main__":
    unittest.main()
