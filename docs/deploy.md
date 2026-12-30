# Running rapd3 as services

How to put rapd3's hub, outlet, sender and workers on machines that keep them running:
Rocky Linux 9 (or another Linux with systemd) for the hub, Linux or macOS for workers.
Host names here are placeholders; a site keeps its own in its private configuration
(ADR 0012).

## What runs where

| Program | Machine | Needs |
| --- | --- | --- |
| Hub, `rapd3 start --no-worker` | One, always on | MongoDB, Redis, a folder for results and files |
| Outlet, `rapd3 outlet` | Beside the hub | MongoDB, Redis |
| A site's sender, such as `rapd3-necat sender follow` | Beside the hub | The beamline's Redis, rapd3's Redis, and to read the images if its settings look at files |
| Worker, `rapd3 worker start NAME` | Each processing machine | The images, mxi, CCP4, Redis, the hub's workers' address |

MongoDB is a replica set, and Redis is one server or a master and replicas behind
Sentinel. rapd3 rides through a change of master in either. The hub itself runs once: a
second one is refused while the first holds the lock in the database. If its machine
fails, start it on another with the same database and the same data folder (see
[Moving the hub](#moving-the-hub)).

## 1. The account

Run rapd3 as a user of its own, with no password, no administrator's rights and no way to
write the raw data. Its services are that user's (systemd user units), so an administrator
is needed only for:

```bash
sudo useradd --create-home --shell /bin/bash rapd3        # or an account from the site's directory
sudo loginctl enable-linger rapd3                         # services start at boot, with no login
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=SUBNET port port=8731 protocol=tcp accept'
sudo firewall-cmd --reload                                # the workers' address, for their network only
```

- **Give a local user a number no other account has or will be given**, with `--uid`: shared
  storage knows people by number, and the site's directory may later hand out the same one.
- **Keep the logs.** Unless `/var/log/journal` is there, Rocky 9 keeps its journal in memory:
  logs are lost at a restart, and `rapd3 service logs` finds nothing. Make it once:
  `sudo mkdir -p /var/log/journal && sudo systemd-tmpfiles --create --prefix /var/log/journal && sudo journalctl --flush`.
- **Reading the images.** The hub does not need to. A sender that looks at files does, and so
  does a worker. Put the user in a group that may read them and not write. `usermod -aG` does
  not add a local user to a directory's group (LDAP): give `/etc/group` a line of the same
  name and number, `GROUP:x:NUMBER:rapd3`.
- **After a change of groups**, `sudo systemctl restart user@$(id -u rapd3).service`, which
  restarts all of its services. Until then they run without the new group.

To work as that user, `sudo machinectl shell rapd3@` (from `systemd-container`) or `ssh`
gives a session in which `systemctl --user` works; `su` and plain `sudo -u` do not.

## 2. Installing

The wheel must hold the website, which is not in git, so an install straight from GitHub
has none. Take the `rapd3-wheel` artifact of a `ci` run on `main`, or build the wheels on
a machine with Node:

```bash
(cd web && npm ci && npm run build)
RAPD3_REQUIRE_WEB=1 uv build --all-packages --out-dir dist
```

The artifact holds only `rapd3`. Build the others from the same commit, with
`uv build --package rapd3-pipelines --wheel --out-dir dist`, and write down the versions
that were tested:

```bash
uv export --all-packages --no-dev --no-emit-workspace --no-hashes -o dist/constraints.txt
```

Copy `dist/` to the server and install from it there, with
[uv](https://docs.astral.sh/uv/), as rapd3's user:

```bash
uv tool install --managed-python --python 3.13 --constraints dist/constraints.txt \
  dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
```

- The hub needs `rapd3-pipelines` even with no worker: it checks each job's settings
  against the pipeline's.
- Add a site's package with another `--with`, such as `--with dist/rapd3_necat-*.whl`.
  Its program is then found by `rapd3 service`, though it is not itself on the `PATH`.
- Every dependency has a ready wheel for x86-64 Rocky 9: no compiler is needed. uv
  brings its own Python.

## 3. Passwords

Never on a command line, so never in a unit file. Each is a file of mode 600 in
`~/.config/rapd3/`, made with `umask 077`:

| File | For |
| --- | --- |
| `mongo-USER.password` | A MongoDB user: the hub's, the outlet's |
| `redis-USER.password` | A Redis user: the hub's, the outlet's |
| `sentinel-USER.password` | The Sentinels' user, if they ask for one |
| `worker-NAME.json` | A worker's own, written when it joins |

`rapd3 redis --site SITE --sender USER` prints the Redis users an administrator makes, on
every server. Where Redis keeps its users in `redis.conf`, save them with `CONFIG REWRITE`
in place of the printed `ACL SAVE`.

## 4. By hand first

Start each program in a terminal, see that it works, then stop it with Ctrl-C:

```bash
rapd3 start --no-worker --data ~/rapd3-data --site SITE \
  --mongo 'mongodb://rapd3@DB1:27017,DB2:27017,DB3:27017/?replicaSet=NAME&authSource=admin' \
  --redis 'redis+sentinel://rapd3-hub@S1:26379,S2:26379,S3:26379/MASTER/0' \
  --workers-listen 0.0.0.0:8731 --tls-cert ~/tls/hub.pem --tls-key ~/tls/hub.key
```

`curl -s http://127.0.0.1:8730/api/v1/health` answers `"ok":true`. The website is on the
same address, on that machine only until sign-in is on.

## 5. As services

Put `rapd3 service install --now --` before the same command, word for word:

```bash
rapd3 service install --now -- start --no-worker --data ~/rapd3-data --site SITE ...
rapd3 service install --now -- outlet --data ~/rapd3-data --site SITE ...
rapd3 service install --now -- rapd3-necat sender follow --site ~/.config/rapd3/sender.toml
rapd3 service install --now -- worker start NAME --hub https://HUB:8731 --ca ~/ca.pem ...
```

- They are `hub`, `outlet`, `sender` and `worker-NAME`; `rapd3 service show -- ...` prints
  one without writing it.
- Any other program can be one, given by its whole path and a name:
  `rapd3 service install --now --name gate -- /path/to/gate --option`.
- A mistyped option is refused at once. So is `--join`, since a token works once: join by
  hand, stop the worker, then install it without `--join`.
- Each is started again 10 s after it stops, whatever the reason, so they need no order:
  one started before MongoDB or Redis is up tries until it is.
- Install again after changing an option: the unit is replaced and the service restarted.
- The `PATH` is that of the shell which installed it. For a worker, that shell must find
  `mxi` and `dimple`.
- A worker may start before its images are mounted: it is given no job that needs them
  until it can read them, and its log says which it cannot read, and why.

These are the same on Linux and macOS, and need no administrator:

```bash
rapd3 service status                       # each service, and whether it runs
rapd3 service logs hub -f                  # the hub also logs to logs/hub.log in its folder
rapd3 service restart outlet
```

`rapd3 service uninstall sender --now` stops one and removes it.

On Linux they are systemd user units, `rapd3-NAME.service`.

### On macOS

They are launchd daemons, `org.rapd3.NAME`, which start at boot with nobody logged in and
log to `~/Library/Logs/rapd3/NAME.log`. Only an administrator can install, change or
remove one. rapd3 does not use `sudo` itself: `install` and `uninstall` print the commands
for a person to run, even with `--now`. ([ADR 0026](adr/0026-services-start-at-boot-on-linux-and-macos.md))

- **Images on a network drive.** macOS refuses a daemon these unless its program has Full
  Disk Access, which is given at the Mac's screen: System Settings, Privacy & Security.
  `install` prints the path of the Python to allow. This has not been tried yet, so see a
  worker read its images (its log says if it cannot) before relying on it.
- **A Python of rapd3's own**, so that the permission covers nothing else and an upgrade
  does not lose it. Install with an exact version, and give the same one when upgrading:

  ```bash
  export UV_PYTHON_INSTALL_DIR=~/.local/share/rapd3/python
  uv tool install --managed-python --python 3.13.18 dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
  ```

- **After a power cut** a Mac stays off unless told otherwise: `sudo pmset -a autorestart 1`.
  With FileVault on, nothing starts until the disk is unlocked.
- **On a person's own Mac**, `rapd3 service install --at-login` makes a launchd agent
  instead. It needs no administrator, starts when its user logs in, and may be refused the
  local network.

### Check it once

Restart the machine and see that all come back with nobody logged in. On Linux, first see
that the kernel it will start (`sudo grubby --default-kernel`) has the drivers its storage
needs: a kernel upgrade usually makes the new one the default, and a parallel file system's
driver may not be built for it.

## Upgrading

```bash
mongodump --uri '...' --db rapd3 --out ~/backup-$(date +%F)     # first: shapes move forward only
uv tool install --force --managed-python --python 3.13 --constraints dist/constraints.txt \
  dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
rapd3 service restart hub        # then each of the others that `rapd3 service status` lists
```

Give the same `--with` packages as before. A restarted hub leaves running jobs with their
workers; a restarted worker's job is queued again. Old and new versions work together, so
workers can follow later.

## Moving the hub

The data folder and the database belong together: `project.id` in the folder names the
database's owner, and the results' files are in the folder.

1. On the new machine, install rapd3 and copy the password files and `--rule-options`, and
   make a TLS certificate that names its address, from the authority the workers already trust.
2. Copy the data folder while the old hub runs, with `rsync -a --exclude hub.json --exclude logs`.
3. Back up the database, and see that no job is running.
4. Stop the outlet and the hub. Signals wait in Redis, so a sender elsewhere may go on.
5. The same `rsync` again, for what came since.
6. Start the hub on the new machine, on the same `--database`, then the outlet.
7. Point each worker at the new address: a worker started with another `--hub` than it
   joined must join again with a new token, unless `hub` in its
   `~/.config/rapd3/worker-NAME.json` is changed to match.

**Moving the sender** is apart from this. Copy its site file, its password and its log, stop
the old one, copy the log again, and start the new one; its `check` should show nothing
missing or pending. Never run two at once: each would get only some of the entries.

To go back, do the same the other way. Never run both on copies of one folder: the
database's lock refuses the second, but the results of a hub are only in its own folder.
