# rapd3's services start at boot, on Linux and macOS alike

*Proposed on 2026-12-26; not yet decided. `rapd3 service` as built still installs launchd agents on macOS.*

One command, `rapd3 service`, keeps any of rapd3's programs running on either system. A service means the same on both: it runs as rapd3's own user, starts at boot with nobody logged in, and is started again when it stops.

| | Linux | macOS |
| --- | --- | --- |
| What is installed | A systemd user unit | A launchd daemon with `UserName` |
| Where | `~/.config/systemd/user/` | `/Library/LaunchDaemons/` |
| An administrator is needed | Once for each machine (`loginctl enable-linger`) | To install, change or remove a service |
| Log | The journal | `~/Library/Logs/rapd3/NAME.log` |

- **rapd3 never runs as root.** On macOS it writes the file in its own user's folder and prints the `sudo` commands that put it in place, for a person to run.
- **Restarting needs no administrator.** `rapd3 service restart NAME` tells the program to stop, and the system starts it again. So an upgrade can be done from afar.
- **`status` and `logs` read the same on both**, as `install`, `show`, `restart` and `uninstall` do.
- **A launchd agent is still there**, with `--at-login`, for a person's own Mac, where everything is on that machine.
- **A program that is not rapd3's**, such as a site's gate, can be a service if it is given by its whole path and a `--name`.
- **A daemon is given what a login would have given it:** `HOME`, `USER`, the installing shell's `PATH`, a limit of open files well over launchd's 256, and `ProcessType` `Interactive`, since launchd otherwise holds back a program's CPU and disk use.
- **A worker takes no job until it can read its storage.** At boot it may start before the images are mounted. Today it would take a job and fail it.

## Why

A launchd agent cannot do this work. It starts only when its user logs in at the screen, and a processing machine has nobody there. macOS also refuses an agent the local network until someone at the screen allows it. On 2026-12-26 a trial agent got "No route to host" from every server it tried, while programs started another way on the same machine reached them. Apple exempts daemons, programs run as root, and command-line tools run from Terminal or over SSH, and says that agents are not exempt (technical note TN3179).

## Considered Options

- **Agents with automatic login.** Rejected: the screen is left logged in, FileVault must be off, and each program still has to be allowed the local network by hand.
- **System units on Linux too.** Rejected: every change would need an administrator, where lingering needs one once.
- **Exempting the network's addresses from macOS's check.** Possible, but it is a setting for the whole machine that lets every program through, and an agent would still wait for a login.
- **Containers.** Rejected on macOS, where they cannot use the GPU. Not needed on Linux.
- **A supervisor of rapd3's own.** Rejected: it would itself need a service.

## Consequences

- With FileVault on, a Mac starts nothing after a restart until its disk is unlocked. From macOS 26 this can be done over SSH, with a password. A machine that must come back by itself has FileVault off.
- A Mac stays off after a power cut unless `pmset autorestart` is on.
- To be tried before this is accepted: that a daemon reaches the network and that mxi can use the GPU from one.
