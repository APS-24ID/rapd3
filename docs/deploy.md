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
  does a worker. Put the user in a group that may read them and not write, before turning
  lingering on: services started earlier lack the group. `usermod -aG` does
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
  `mxi` and `dimple`, and `sherd` if it is to run it.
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

## Adding a worker

A machine that can reach the hub's workers' address and Redis, and read the images. These
steps are for Linux; on macOS see also [On macOS](#on-macos).

**1. The images.** Mount them read-only: a worker writes only in its own folder. Shared
storage knows people by number, and a number may belong to someone else on this machine, so
a writable mount could let one of its users change another's files. Time a read of a large
file: a dataset is read about twice, so over a slow network that, and not the processor,
sets how long a job takes.

**2. The account,** as in [section 1](#1-the-account), in this order: the user, its group,
then lingering. No port is opened: a worker only connects outwards.

**3. The programs,** as that user. `mxi-cuda` in place of `mxi` for an NVIDIA GPU;
`rapd3-strategy` only for plans from snapshots; a site's package is not needed.

```bash
uv tool install --managed-python --python 3.13 --constraints dist/constraints.txt \
  dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
uv tool install --managed-python --python 3.13 mxi
uv tool install --managed-python --python 3.13 git+https://github.com/APS-24ID/rapd3-strategy
```

CCP4 gives `dimple` and DIALS. Put its own `etc` and `bin` folders on the `PATH`, not a
wrapper's: rapd3 looks for `ccp4.setup-sh` beside `dimple`.

**4. Try it before it joins,** on a dataset you know:

```bash
rapd3 run mxi-reduce --master /data/known_master.h5 --workdir ~/trial/1 -j 24
rapd3 run mxi-reduce --master /data/known_master.h5 --workdir ~/trial/2 -j 24 --gpu --set gpu=true
```

**5. A token and a Redis user.** On the hub's machine, `rapd3 pool add-worker NAME --data
~/rapd3-data` prints a token, good for 24 hours and for one use, and an `ACL SETUSER` line. An
administrator runs that line on every Redis server, then `ACL SAVE`, or `CONFIG REWRITE` where
users are kept in `redis.conf`. The line holds only a hash; the token is a secret, so send it to
the new machine in a file of mode 600, with the authority's certificate beside it.

**6. Join,** by hand. When it says `worker NAME ready for ...`, stop it with Ctrl-C:

```bash
rapd3 worker start NAME --hub https://HUB:8731 --ca ~/ca.pem --join "$(cat ~/token)" \
  --storage STORAGE=/data -j 24 --upload --rank 5
```

- `--storage` gives the sender's name for the storage, and where it is mounted here.
- `--upload` sends result files to the hub, for a machine that does not share its folder.
- `--rank`: of the free workers that can take a job, the lowest rank gets it.
- `-j` is how many threads a job may use: fewer than all, if the machine has other work.
- `--gpu` says that it has a GPU to use. Leave it out if step 4 was no faster with it.

**7. As a service:** the same command without `--join`, after `rapd3 service install --now --`,
from a shell with the `PATH` of step 3.

**8. See a real job through.** Joining does not show that it can read the images: it lists only
the top of each storage, which may be open when the folders below are not. Queue the same
known dataset twice at once, so that this worker and another each take one, and compare them.
"cannot read the dataset: Permission denied" from a service, when a shell can read it, means
that its services started before the user was in the group: see [section 1](#1-the-account).

`rapd3 pool remove-worker NAME` takes one away.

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
