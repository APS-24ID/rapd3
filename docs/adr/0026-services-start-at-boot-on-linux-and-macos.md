# rapd3's services start at boot, on Linux and macOS alike

*Proposed on 2026-12-26, accepted on 2026-12-29 after a trial daemon. On macOS, reading a network drive from a daemon is not yet shown to work: see the trial.*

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
- **A worker is given no job whose images it cannot read.** At boot it may start before they are mounted. It names to the hub only the storage it can read, looks again every 10 s, and says why it cannot read the rest.

## Why

A launchd agent cannot do this work. It starts only when its user logs in at the screen, and a processing machine has nobody there. macOS also refuses an agent the local network until someone at the screen allows it. On 2026-12-26 a trial agent got "No route to host" from every server it tried, while programs started another way on the same machine reached them. Apple exempts daemons, programs run as root, and command-line tools run from Terminal or over SSH, and says that agents are not exempt (technical note TN3179).

## The trial

On 2026-12-29 a trial daemon ran once on a processing Mac, beside the same program over SSH:

| | Over SSH | Daemon |
| --- | --- | --- |
| The database, Redis and the hub, on other machines | Reached | Reached |
| A test dataset through mxi on the GPU | 33 s | 32 s |
| Limit of open files | 256 | 65,536 |
| Images on a network drive | Read | Refused: "Operation not permitted" |

macOS keeps network drives behind a privacy permission (`SystemPolicyNetworkVolumes`). Programs started over SSH were allowed it there. A daemon has no screen to ask at, so macOS refuses it. This applies to a drive mounted over NFS from the same machine too.

The way round it, not yet tried, is to give Full Disk Access to the program that launchd starts, which for rapd3 is its Python. That is done by hand at the Mac's screen, or by a management profile. It is broad: whatever that Python runs as a service can read everything its user can. uv's Python has no developer's signature, so macOS probably knows it only by its exact contents, and a new version would have to be allowed again. So on macOS rapd3 is given a Python of its own, at an exact version, which no other tool shares and no upgrade replaces unasked.

**On Linux**, the hub, outlet, a sender and a site's own program were installed this way on a Rocky Linux 9 server on 2026-12-30. After a restart of the machine all four were running again with nobody logged in, and a worker elsewhere went on without a restart of its own. The same restart moved Redis to another master.

## Considered Options

- **Agents with automatic login.** Rejected: the screen is left logged in, FileVault must be off, and each program still has to be allowed the local network by hand.
- **System units on Linux too.** Rejected: every change would need an administrator, where lingering needs one once.
- **Exempting the network's addresses from macOS's check.** Possible, but it is a setting for the whole machine that lets every program through, and an agent would still wait for a login.
- **Containers.** Rejected on macOS, where they cannot use the GPU. Not needed on Linux.
- **A supervisor of rapd3's own.** Rejected: it would itself need a service.

## Consequences

- With FileVault on, a Mac starts nothing after a restart until its disk is unlocked. From macOS 26 this can be done over SSH, with a password. A machine that must come back by itself has FileVault off.
- A Mac stays off after a power cut unless `pmset autorestart` is on.
- Until Full Disk Access has been shown to be enough, a worker on macOS that reads a network drive is started by hand over SSH. The hub and the outlet do not read the images. `rapd3 process` and a sender that sends pictures do.
- To be tried: a daemon whose Python has Full Disk Access reading the images, and doing so again after a restart. Linux has no such rule.
