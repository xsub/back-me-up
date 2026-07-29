from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

import bmu


def source(path: str) -> bmu.BackupSource:
    return bmu.BackupSource(original=path, path=Path(path))


def config(
    *,
    delete: bool = False,
    preserve_acls: bool = False,
    preserve_xattrs: bool = False,
) -> bmu.BackupConfig:
    return bmu.BackupConfig(
        data_host="backup.example.com",
        data_target_dir="/srv/backups/",
        backup_dirs=("/home/me/Documents", "/srv/app/data"),
        exclude_patterns=("*.iso", ".cache/"),
        delete=delete,
        preserve_acls=preserve_acls,
        preserve_xattrs=preserve_xattrs,
    )


class ConfigTests(TestCase):
    def test_loads_example_config(self) -> None:
        loaded = bmu.load_config(Path(__file__).with_name("config.example.yml"))

        self.assertEqual(loaded.data_host, "backup.example.com")
        self.assertEqual(loaded.data_target_dir, "/srv/backups/")
        self.assertEqual(loaded.backup_dirs[0], "/home/user/Documents")
        self.assertFalse(loaded.delete)

    def test_rejects_unknown_keys(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.yml"
            path.write_text(
                "data_host: backup.example.com\n"
                "data_target_dir: /srv/backups/\n"
                "backup_dirs: [/tmp/data]\n"
                "exclude_patterns: []\n"
                "unexpected: true\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(SystemExit, "Unknown top-level"):
                bmu.load_config(path)

    def test_config_argument_defaults_to_local_file(self) -> None:
        self.assertEqual(bmu.parse_args([]).config, bmu.DEFAULT_CONFIG_PATH)
        self.assertEqual(bmu.DEFAULT_CONFIG_PATH.name, "config.yml")
        self.assertEqual(
            bmu.parse_args(["--config", "other.yml"]).config,
            Path("other.yml"),
        )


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
    def test_builds_one_command_for_multiple_sources(self) -> None:
        sources = [
            source("/home/me/Documents"),
            source("/srv/app/data"),
        ]
        configured = bmu.BackupConfig(
            data_host="backup.example.com",
            data_target_dir="/SOME DIR/",
            backup_dirs=tuple(item.original for item in sources),
            exclude_patterns=("*.[iI][sS][oO]",),
        )

        command = bmu.rsync_command(configured, sources, dry_run=False)

        self.assertEqual(command[-3:-1], ["/home/me/Documents", "/srv/app/data"])
        self.assertEqual(command[-1], "backup.example.com:'/SOME DIR/'")
        self.assertEqual(command[command.index("-e") + 1], "ssh")
        self.assertIn("--exclude=*.[iI][sS][oO]", command)
        self.assertIn(
            "--rsync-path=mkdir -p '/SOME DIR' && rsync",
            command,
        )

    def test_dry_run_is_itemized(self) -> None:
        command = bmu.rsync_command(
            config(),
            [source("/tmp/Documents")],
            dry_run=True,
        )

        self.assertIn("--dry-run", command)
        self.assertIn("--itemize-changes", command)

    def test_progress_is_optional(self) -> None:
        source_list = [source("/tmp/Documents")]

        without_progress = bmu.rsync_command(
            config(),
            source_list,
            dry_run=False,
        )
        with_progress = bmu.rsync_command(
            config(),
            source_list,
            dry_run=False,
            progress=True,
        )

        self.assertNotIn("--progress", without_progress)
        self.assertIn("--progress", with_progress)

    def test_applies_optional_rsync_flags(self) -> None:
        command = bmu.rsync_command(
            config(delete=True, preserve_acls=True, preserve_xattrs=True),
            [source("/tmp/Documents")],
            dry_run=False,
        )

        self.assertIn("--delete", command)
        self.assertIn("-A", command)
        self.assertIn("-X", command)

    def test_requires_at_least_one_source(self) -> None:
        with self.assertRaisesRegex(ValueError, "At least one"):
            bmu.rsync_command(config(), [], dry_run=False)


if __name__ == "__main__":
    main()
