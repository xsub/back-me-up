# Back Me Up (BMU)

Back Me Up is a small Python wrapper that backs up a configured list of local
directories to one remote host using rsync over SSH. The full list is
transferred in a single SSH session.

## Requirements

- Python 3.9 or newer
- `rsync` on the local and remote hosts
- `ssh` with passwordless key authentication or an SSH agent
- PyYAML, installed from `requirements.txt`

## Configure

Install the Python dependency:

```sh
python3 -m pip install -r requirements.txt
```

Create your private configuration from the publishable example:

```sh
cp config.example.yml config.yml
```

Edit `config.yml`:

```yaml
data_host: backup.example.com
data_target_dir: /srv/backups/

backup_dirs:
  - /home/user/Documents
  - /srv/application/data

exclude_patterns:
  - "*.iso"
  - ".cache/"

rsync:
  delete: false
  preserve_acls: false
  preserve_xattrs: false
```

`config.yml` is the default runtime configuration and is ignored by Git, so
host names and local paths are not published. `config.example.yml` contains
neutral values suitable for the repository.

No SSH username or key configuration is needed. The wrapper uses plain `ssh`
and relies on the connection that already works:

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

Edit `exclude_patterns` to control exclusions. The example skips disk images,
virtual-machine images, caches, `node_modules`, and `.DS_Store`.

To exclude a directory at any depth, add an rsync filter pattern such as:

```yaml
exclude_patterns:
  - "**/Documents/private-project/"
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

The default configuration is `config.yml` beside `bmu.py`. Use a particular
file with `--config` or `-c`:

```sh
./bmu.py --config config.example.yml --dry-run
./bmu.py -c /path/to/another-backup.yml --progress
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

Remote files are not deleted by default. Set `rsync.delete: true` only when the
remote copy should mirror local deletions. Always run with `--dry-run` after
enabling deletion.

For versioned, deduplicated, encrypted backups with retention policies, use a
backup tool such as BorgBackup or Restic instead. For a current remote mirror,
rsync remains the appropriate transfer engine and this script handles
selection, validation, and exclusions around it.
