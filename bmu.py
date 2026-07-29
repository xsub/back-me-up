#!/usr/bin/env python3
"""
Small rsync-over-SSH backup wrapper.

Usage:
  ./bmu.py
  ./bmu.py --one Documents
  ./bmu.py --one /srv/app/data --dry-run
  ./bmu.py --progress

Edit BACKUP_DIRS_LIST before first use.
"""

from __future__ import annotations

import argparse
import logging
import posixpath
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


DATA_HOST = "backup.example.com"
DATA_TARGET_DIR = "/srv/backups/"

# Configure the local directories you want to back up.
BACKUP_DIRS_LIST = [
    "/home/user/Documents",
    # "/srv/application/data",
    # "/etc",
]

# rsync exclude patterns are case-sensitive, so extensions use character classes.
BLACKLIST_PATTERNS = [
    "*.[iI][sS][oO]",
    "*.[iI][mM][gG]",
    "*.[dD][mM][gG]",
    "*.[qQ][cC][oO][wW]2",
    "*.[vV][dD][iI]",
    "*.[vV][mM][dD][kK]",
    "*.[oO][vV][aA]",
    ".cache/",
    ".Trash-*/",
    "__pycache__/",
    ".pytest_cache/",
    "node_modules/",
    ".DS_Store",
]

RSYNC_BASE_ARGS = [
    "-a",
    "-H",
    "--numeric-ids",
    "--partial",
    "--human-readable",
    "--stats",
]

# Keep false unless the remote backup should exactly mirror deletions locally.
RSYNC_DELETE = False

# Enable only when both local and remote rsync builds support these metadata types.
PRESERVE_ACLS = False
PRESERVE_XATTRS = False


@dataclass(frozen=True)
class BackupSource:
    original: str
    path: Path

    @property
    def name(self) -> str:
        return self.path.name


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Back up configured directories to DATA_HOST with rsync over SSH."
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


def configured_sources() -> list[BackupSource]:
    sources: list[BackupSource] = []
    for item in BACKUP_DIRS_LIST:
        path = Path(item).expanduser().resolve(strict=False)
        sources.append(BackupSource(original=item, path=path))
    return sources


def select_sources(
    sources: Sequence[BackupSource], one: str | None
) -> list[BackupSource]:
    if not sources:
        raise SystemExit("BACKUP_DIRS_LIST is empty; add at least one directory.")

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
        raise SystemExit(f"No configured directory matches {one!r}. Known names: {known}")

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
        raise SystemExit(f"Duplicate directory basenames would collide remotely: {names}")


def normalize_remote_dir(path: str) -> str:
    normalized = posixpath.normpath(path)
    if not normalized.startswith("/"):
        raise SystemExit("DATA_TARGET_DIR must be an absolute remote path.")
    return normalized


def rsync_command(
    sources: Sequence[BackupSource], dry_run: bool, progress: bool = False
) -> list[str]:
    if not sources:
        raise ValueError("At least one backup source is required.")

    remote_base_dir = normalize_remote_dir(DATA_TARGET_DIR)

    command = ["rsync", *RSYNC_BASE_ARGS]

    if dry_run:
        command.extend(["--dry-run", "--itemize-changes"])
    if progress:
        command.append("--progress")
    if RSYNC_DELETE:
        command.append("--delete")
    if PRESERVE_ACLS:
        command.append("-A")
    if PRESERVE_XATTRS:
        command.append("-X")

    command.extend(f"--exclude={pattern}" for pattern in BLACKLIST_PATTERNS)
    command.extend(["-e", "ssh"])

    # Ensure the configured remote base directory exists before rsync starts.
    command.append(f"--rsync-path=mkdir -p {shlex.quote(remote_base_dir)} && rsync")

    # No trailing slash: rsync preserves each source basename below the target.
    command.extend(str(source.path) for source in sources)
    remote_destination = f"{DATA_HOST}:{shlex.quote(remote_base_dir + '/')}"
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

    sources = select_sources(configured_sources(), args.one)
    validate_sources(sources)
    remote_base_dir = normalize_remote_dir(DATA_TARGET_DIR)

    for source in sources:
        logging.info(
            "Syncing %s -> %s:%s/%s/",
            source.path,
            DATA_HOST,
            remote_base_dir,
            source.name,
        )

    rc = run_command(
        rsync_command(sources, args.dry_run, args.progress),
        args.verbose,
    )
    if rc != 0:
        logging.error("rsync failed with exit code %s.", rc)
        return rc

    logging.info("Backup completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
