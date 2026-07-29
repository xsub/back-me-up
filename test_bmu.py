from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

import bmu


def source(path: str) -> bmu.BackupSource:
    return bmu.BackupSource(original=path, path=Path(path))


class SelectSourcesTests(TestCase):
    def setUp(self) -> None:
        self.sources = [
            source("/home/me/Documents"),
            source("/srv/app/data"),
        ]

    def test_selects_one_source_by_basename(self) -> None:
        self.assertEqual(
            bmu.select_sources(self.sources, "Documents"),
            [self.sources[0]],
        )

    def test_rejects_unknown_source(self) -> None:
        with self.assertRaisesRegex(SystemExit, "No configured directory"):
            bmu.select_sources(self.sources, "unknown")


class RsyncCommandTests(TestCase):
    @patch.object(bmu, "DATA_TARGET_DIR", "/SOME DIR/")
    @patch.object(bmu, "DATA_HOST", "backup.example.com")
    def test_builds_one_command_for_multiple_sources(self) -> None:
        sources = [
            source("/home/me/Documents"),
            source("/srv/app/data"),
        ]

        command = bmu.rsync_command(sources, dry_run=False)

        self.assertEqual(command[-3:-1], ["/home/me/Documents", "/srv/app/data"])
        self.assertEqual(command[-1], "backup.example.com:'/SOME DIR/'")
        self.assertEqual(command[command.index("-e") + 1], "ssh")
        self.assertIn("--exclude=*.[iI][sS][oO]", command)
        self.assertIn(
            "--rsync-path=mkdir -p '/SOME DIR' && rsync",
            command,
        )

    def test_dry_run_is_itemized(self) -> None:
        command = bmu.rsync_command([source("/tmp/Documents")], dry_run=True)

        self.assertIn("--dry-run", command)
        self.assertIn("--itemize-changes", command)

    def test_progress_is_optional(self) -> None:
        source_list = [source("/tmp/Documents")]

        without_progress = bmu.rsync_command(source_list, dry_run=False)
        with_progress = bmu.rsync_command(
            source_list,
            dry_run=False,
            progress=True,
        )

        self.assertNotIn("--progress", without_progress)
        self.assertIn("--progress", with_progress)

    def test_requires_at_least_one_source(self) -> None:
        with self.assertRaisesRegex(ValueError, "At least one"):
            bmu.rsync_command([], dry_run=False)


if __name__ == "__main__":
    main()
