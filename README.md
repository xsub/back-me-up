# Back Me Up (BMU)

Back Me Up is a small Python wrapper that backs up a configured list of local
directories to one remote host using rsync over SSH. The full list is
transferred in a single SSH session.

## Requirements

- Python 3.9 or newer
- `rsync` on the local and remote hosts
- `ssh` with passwordless key authentication or an SSH agent

## Configure

Edit the constants near the top of `bmu.py`:

```python
DATA_HOST = "backup.example.com"
DATA_TARGET_DIR = "/srv/backups/"

BACKUP_DIRS_LIST = [
    "/home/user/Documents",
    "/srv/application/data",
]
```

No SSH username or key configuration is needed in the script. It uses plain
`ssh` and relies on the connection that already works:

```sh
ssh backup.example.com
```

Each source is stored below the target using its basename:

```text
/home/user/Documents  ->  backup.example.com:/srv/backups/Documents/
/srv/application/data ->  backup.example.com:/srv/backups/data/
```

Directories with duplicate basenames are rejected because they would share a
remote destination.

Edit `BLACKLIST_PATTERNS` to control exclusions. The defaults skip disk images,
virtual-machine images, caches, `node_modules`, and `.DS_Store`.

To exclude a directory at any depth, add an rsync filter pattern such as:

```python
BLACKLIST_PATTERNS = [
    # Existing patterns...
    "**/Documents/private-project/",
]
```

## Run

Make the script executable once:

```sh
chmod +x bmu.py
```

Preview all configured backups:

```sh
./bmu.py --dry-run
```

Back up all configured directories:

```sh
./bmu.py
```

Back up only one configured directory, selected by basename or full path:

```sh
./bmu.py --one Documents
./bmu.py --one /home/me/Documents
```

Add `--verbose` to print the generated rsync command.

Show per-file transfer progress during an interactive backup:

```sh
./bmu.py --progress
./bmu.py --one Documents --progress
```

Progress is opt-in so scheduled backups and cron logs remain concise.

## Deletion behavior

Remote files are not deleted by default. Set `RSYNC_DELETE = True` only when
the remote copy should mirror local deletions. Always run with `--dry-run`
after enabling deletion.

For versioned, deduplicated, encrypted backups with retention policies, use a
backup tool such as BorgBackup or Restic instead. For a current remote mirror,
rsync remains the appropriate transfer engine and this script handles
selection, validation, and exclusions around it.
