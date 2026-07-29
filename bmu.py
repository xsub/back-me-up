#!/usr/bin/env python3
"""
Small rsync-over-SSH backup wrapper.

Usage:
  ./bmu.py
  ./bmu.py --config config.example.yml --dry-run
  ./bmu.py --one Documents
  ./bmu.py --progress

Copy config.example.yml to config.local.yml and edit it before first use.
"""

from __future__ import annotations

import argparse
import logging
import posixpath
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence


DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.local.yml")
EXAMPLE_CONFIG_PATH = Path(__file__).with_name("config.example.yml")

RSYNC_BASE_ARGS = [
    "-a",
    "-H",
    "--numeric-ids",
    "--partial",
    "--human-readable",
    "--stats",
]


@dataclass(frozen=True)
class BackupConfig:
    data_host: str
    data_target_dir: str
    backup_dirs: tuple[str, ...]
    exclude_patterns: tuple[str, ...]
    delete: bool = False
    preserve_acls: bool = False
    preserve_xattrs: bool = False


@dataclass(frozen=True)
class BackupSource:
    original: str
    path: Path

    @property
    def name(self) -> str:
        return self.path.name


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Back up directories from a YAML config using rsync over SSH."
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        metavar="FILE",
        help="YAML configuration file (default: config.local.yml beside bmu.py).",
    )
    parser.add_argument(
        "--one",
        metavar="DIRECTORY_NAME",
        help=(
            "Only sync one configured directory. Match by basename, for example "
            "'Documents', or by full configured path."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what rsync would do without copying files.",
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Show per-file transfer progress.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Print each rsync command before it runs.",
    )
    return parser.parse_args(argv)


def require_mapping(value: Any, location: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SystemExit(f"{location} must be a YAML mapping.")
    if any(not isinstance(key, str) for key in value):
        raise SystemExit(f"{location} keys must be strings.")
    return value


def require_string(mapping: Mapping[str, Any], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"Config value {key!r} must be a non-empty string.")
    return value


def require_string_list(
    mapping: Mapping[str, Any], key: str, *, allow_empty: bool
) -> tuple[str, ...]:
    value = mapping.get(key)
    if not isinstance(value, list):
        raise SystemExit(f"Config value {key!r} must be a list of strings.")
    if not allow_empty and not value:
        raise SystemExit(f"Config value {key!r} must not be empty.")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise SystemExit(f"Config value {key!r} must contain only non-empty strings.")
    return tuple(value)


def optional_bool(mapping: Mapping[str, Any], key: str, default: bool) -> bool:
    value = mapping.get(key, default)
    if not isinstance(value, bool):
        raise SystemExit(f"Config value rsync.{key} must be true or false.")
    return value


def reject_unknown_keys(
    mapping: Mapping[str, Any], allowed: set[str], location: str
) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        names = ", ".join(repr(key) for key in unknown)
        raise SystemExit(f"Unknown {location} config key(s): {names}")


def load_config(path: Path) -> BackupConfig:
    try:
        import yaml
    except ModuleNotFoundError:
        raise SystemExit(
            "PyYAML is required. Install dependencies with "
            "'python3 -m pip install -r requirements.txt'."
        ) from None

    config_path = path.expanduser()
    try:
        raw_config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        message = f"Config file not found: {config_path}"
        if config_path == DEFAULT_CONFIG_PATH:
            message += (
                f"\nCopy {EXAMPLE_CONFIG_PATH.name} "
                f"to {DEFAULT_CONFIG_PATH.name}."
            )
        raise SystemExit(message) from None
    except OSError as exc:
        raise SystemExit(f"Cannot read config file {config_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise SystemExit(f"Invalid YAML in {config_path}: {exc}") from exc

    config = require_mapping(raw_config, "Config root")
    reject_unknown_keys(
        config,
        {
            "data_host",
            "data_target_dir",
            "backup_dirs",
            "exclude_patterns",
            "rsync",
        },
        "top-level",
    )

    rsync = require_mapping(config.get("rsync", {}), "Config value 'rsync'")
    reject_unknown_keys(
        rsync,
        {"delete", "preserve_acls", "preserve_xattrs"},
        "rsync",
    )

    loaded = BackupConfig(
        data_host=require_string(config, "data_host"),
        data_target_dir=require_string(config, "data_target_dir"),
        backup_dirs=require_string_list(config, "backup_dirs", allow_empty=False),
        exclude_patterns=require_string_list(
            config, "exclude_patterns", allow_empty=True
        ),
        delete=optional_bool(rsync, "delete", False),
        preserve_acls=optional_bool(rsync, "preserve_acls", False),
        preserve_xattrs=optional_bool(rsync, "preserve_xattrs", False),
    )
    normalize_remote_dir(loaded.data_target_dir)
    return loaded


def configured_sources(config: BackupConfig) -> list[BackupSource]:
    sources: list[BackupSource] = []
    for item in config.backup_dirs:
        path = Path(item).expanduser().resolve(strict=False)
        sources.append(BackupSource(original=item, path=path))
    return sources


def select_sources(
    sources: Sequence[BackupSource], one: str | None
) -> list[BackupSource]:
    if not sources:
        raise SystemExit("Config backup_dirs is empty; add at least one directory.")

    if one is None:
        return list(sources)

    requested = Path(one).expanduser().resolve(strict=False)
    matches = [
        source
        for source in sources
        if one == source.name
        or one == source.original
        or requested == source.path
    ]

    if not matches:
        known = ", ".join(source.name for source in sources)
        raise SystemExit(
            f"No configured directory matches {one!r}. Known names: {known}"
        )

    if len(matches) > 1:
        paths = ", ".join(str(source.path) for source in matches)
        raise SystemExit(f"{one!r} is ambiguous; use a full path. Matches: {paths}")

    return matches


def validate_sources(sources: Iterable[BackupSource]) -> None:
    seen_names: set[str] = set()
    duplicate_names: set[str] = set()

    for source in sources:
        if not source.name:
            raise SystemExit("Do not configure filesystem root; use named directories.")
        if not source.path.exists():
            raise SystemExit(f"Configured directory does not exist: {source.path}")
        if not source.path.is_dir():
            raise SystemExit(f"Configured source is not a directory: {source.path}")
        if source.name in seen_names:
            duplicate_names.add(source.name)
        seen_names.add(source.name)

    if duplicate_names:
        names = ", ".join(sorted(duplicate_names))
        raise SystemExit(
            f"Duplicate directory basenames would collide remotely: {names}"
        )


def normalize_remote_dir(path: str) -> str:
    normalized = posixpath.normpath(path)
    if not normalized.startswith("/"):
        raise SystemExit("Config data_target_dir must be an absolute remote path.")
    return normalized


def rsync_command(
    config: BackupConfig,
    sources: Sequence[BackupSource],
    dry_run: bool,
    progress: bool = False,
) -> list[str]:
    if not sources:
        raise ValueError("At least one backup source is required.")

    remote_base_dir = normalize_remote_dir(config.data_target_dir)

    command = ["rsync", *RSYNC_BASE_ARGS]

    if dry_run:
        command.extend(["--dry-run", "--itemize-changes"])
    if progress:
        command.append("--progress")
    if config.delete:
        command.append("--delete")
    if config.preserve_acls:
        command.append("-A")
    if config.preserve_xattrs:
        command.append("-X")

    command.extend(f"--exclude={pattern}" for pattern in config.exclude_patterns)
    command.extend(["-e", "ssh"])

    # Ensure the configured remote base directory exists before rsync starts.
    command.append(f"--rsync-path=mkdir -p {shlex.quote(remote_base_dir)} && rsync")

    # No trailing slash: rsync preserves each source basename below the target.
    command.extend(str(source.path) for source in sources)
    remote_destination = f"{config.data_host}:{shlex.quote(remote_base_dir + '/')}"
    command.append(remote_destination)
    return command


def run_command(command: Sequence[str], verbose: bool) -> int:
    if verbose:
        logging.info("Running: %s", " ".join(shlex.quote(part) for part in command))
    completed = subprocess.run(command, check=False)
    return completed.returncode


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if shutil.which("rsync") is None:
        raise SystemExit("rsync is not installed or not in PATH.")
    if shutil.which("ssh") is None:
        raise SystemExit("ssh is not installed or not in PATH.")

    config = load_config(args.config)
    sources = select_sources(configured_sources(config), args.one)
    validate_sources(sources)
    remote_base_dir = normalize_remote_dir(config.data_target_dir)

    for source in sources:
        logging.info(
            "Syncing %s -> %s:%s/%s/",
            source.path,
            config.data_host,
            remote_base_dir,
            source.name,
        )

    rc = run_command(
        rsync_command(config, sources, args.dry_run, args.progress),
        args.verbose,
    )
    if rc != 0:
        logging.error("rsync failed with exit code %s.", rc)
        return rc

    logging.info("Backup completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
