from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from services.neon_migrations import MigrationError, discover_migrations  # noqa: E402


class NeonMigrationTests(unittest.TestCase):
    def test_discovers_migrations_in_version_order_with_stable_checksums(self) -> None:
        with TemporaryDirectory() as tmpdir:
            migrations_dir = Path(tmpdir)
            (migrations_dir / "0002_second.sql").write_text(
                "CREATE TABLE second_table (id INTEGER);",
                encoding="utf-8",
            )
            (migrations_dir / "0001_first.sql").write_text(
                "CREATE TABLE first_table (id INTEGER);",
                encoding="utf-8",
            )

            first_discovery = discover_migrations(migrations_dir)
            second_discovery = discover_migrations(migrations_dir)

            self.assertEqual([migration.version for migration in first_discovery], ["0001", "0002"])
            self.assertEqual(
                [migration.checksum for migration in first_discovery],
                [migration.checksum for migration in second_discovery],
            )

    def test_rejects_migration_filename_without_ordered_version(self) -> None:
        with TemporaryDirectory() as tmpdir:
            migrations_dir = Path(tmpdir)
            (migrations_dir / "initial.sql").write_text("SELECT 1;", encoding="utf-8")

            with self.assertRaisesRegex(MigrationError, "invalid migration filename"):
                discover_migrations(migrations_dir)

    def test_checksum_is_independent_of_platform_line_endings(self) -> None:
        with TemporaryDirectory() as tmpdir:
            migrations_dir = Path(tmpdir)
            path = migrations_dir / "0001_initial.sql"
            path.write_bytes(b"SELECT 1;\nSELECT 2;\n")
            lf_migration = discover_migrations(migrations_dir)[0]

            path.write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
            crlf_migration = discover_migrations(migrations_dir)[0]

            self.assertEqual(lf_migration.checksum, crlf_migration.checksum)
            self.assertIn(lf_migration.checksum, crlf_migration.accepted_checksums)

    def test_repo_migrations_include_ordered_player_events_migration(self) -> None:
        migrations = discover_migrations()
        versions = [migration.version for migration in migrations]
        self.assertEqual(versions, ["0001", "0002", "0003", "0004", "0005", "0006", "0007"])
        player_events_migration = next(
            migration for migration in migrations if migration.version == "0006"
        )
        self.assertEqual(player_events_migration.name, "player_events")
        self.assertIn("CREATE TABLE IF NOT EXISTS player_events", player_events_migration.sql)
        self.assertIn("ux_player_events_request_id", player_events_migration.sql)


if __name__ == "__main__":
    unittest.main()
