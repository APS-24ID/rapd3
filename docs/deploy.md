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
| A site's sender, such as `rapd3-necat sender follow` | Beside the hub | The beamline's Redis, rapd3's Redis |
| Worker, `rapd3 worker start NAME` | Each processing machine | The images, mxi, CCP4, Redis, the hub's workers' address |

MongoDB is a replica set, and Redis is one server or a master and replicas behind
Sentinel. rapd3 rides through a change of master in either. The hub itself runs once: a
second one is refused while the first holds the lock in the database. If its machine
fails, start it on another with the same database and the same data folder (see
[Moving the hub](#moving-the-hub)).

## 1. The account

Run rapd3 as a user of its own, with no rights over the raw data. Its services are that
user's (systemd user units), so an administrator is needed only for:

```bash
sudo loginctl enable-linger rapd3                         # services start at boot, with no login
sudo firewall-cmd --permanent --add-port=8731/tcp         # the workers' address
sudo firewall-cmd --reload
```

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

Copy `dist/*.whl` to the server and install them there, with
[uv](https://docs.astral.sh/uv/), as rapd3's user:

```bash
uv tool install --python 3.13 dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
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

- They are `rapd3-hub`, `rapd3-outlet`, `rapd3-sender` and `rapd3-worker-NAME`;
  `rapd3 service show -- ...` prints a unit without writing it.
- A mistyped option is refused at once. So is `--join`, since a token works once: join by
  hand, stop the worker, then install it without `--join`.
- Each is started again 10 s after it stops, whatever the reason, so they need no order:
  one started before MongoDB or Redis is up tries until it is.
- Install again after changing an option: the unit is replaced and the service restarted.
- The `PATH` is that of the shell which installed it. For a worker, that shell must find
  `mxi` and `dimple`.

```bash
systemctl --user status 'rapd3-*'
journalctl --user -u rapd3-hub -f          # the hub also logs to logs/hub.log in its folder
systemctl --user restart rapd3-outlet
rapd3 service uninstall sender --now
```

On macOS they are launchd agents, `org.rapd3.NAME`, logging to
`~/Library/Logs/rapd3/NAME.log`. An agent runs only while its user is logged in, so a
worker there needs automatic login.

**Check it once:** restart the machine and see that all come back with nobody logged in.

## Upgrading

```bash
mongodump --uri '...' --db rapd3 --out ~/backup-$(date +%F)     # first: shapes move forward only
uv tool install --force --python 3.13 dist/rapd3-0*.whl --with dist/rapd3_pipelines-*.whl
systemctl --user restart 'rapd3-*'
```

Give the same `--with` packages as before. A restarted hub leaves running jobs with their
workers; a restarted worker's job is queued again. Old and new versions work together, so
workers can follow later.

## Moving the hub

The data folder and the database belong together: `project.id` in the folder names the
database's owner, and the results' files are in the folder.

1. Copy the data folder to the new machine while the old hub runs, with `rsync -a`.
2. Stop the sender, the outlet and the hub. Signals wait on the beamline's stream.
3. `rsync -a` again, for what came since.
4. Start the hub on the new machine, on the same `--database`, then the outlet and sender.
5. Point each worker at the new address: a worker started with another `--hub` than it
   joined must join again with a new token, unless `hub` in its
   `~/.config/rapd3/worker-NAME.json` is changed to match.

To go back, do the same the other way. Never run both on copies of one folder: the
database's lock refuses the second, but the results of a hub are only in its own folder.
