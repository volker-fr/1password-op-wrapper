# Install: see what a 1Password request is for

When a script or an AI agent uses the 1Password CLI (`op`), 1Password asks you to approve it without saying what it wants. This tool shows a card at the top of the screen, next to that prompt:

```
READ SECRET: Docker Hub > credential (vault Employee)
Command          docker pull alpine:latest
Claude session   Update base images
Script           docker-credential-op < docker
Folder           ~/projects/infra
```

The card stays until you approve or cancel. Your scripts keep calling `op` as before.

## 1. Check the requirements

- Linux with a desktop session (X11, or Wayland with XWayland). macOS is not supported.
- The 1Password CLI, connected to the desktop app: `op vault list` works.
- Two packages:

| System | Command |
| --- | --- |
| Ubuntu, Debian | `sudo apt install python3-gi gir1.2-gtk-3.0 jq` |
| Fedora | `sudo dnf install python3-gobject gtk3 jq` |

## 2. Install

```sh
git clone https://github.com/volker-fr/1password-op-wrapper.git ~/.local/share/1password-op-wrapper
~/.local/share/1password-op-wrapper/install.sh
```

The installer checks the requirements, links `~/bin/op` to the clone, and shows a sample card for 8 seconds. An existing `~/bin/op` is kept as a backup. Keep the cloned folder: the link points into it.

If the installer prints an `export PATH=...` line, add it to the end of `~/.bashrc` or `~/.zshrc`.

## 3. Check that it works

Open a **new** terminal and restart running agents such as Claude Code, then run:

```sh
type op          # must print .../bin/op, not /usr/bin/op
op signin        # only if op asks you to
op vault list
```

If 1Password asks for approval, the card appears about two seconds later. If no approval is needed, no card appears. That is expected: 1Password remembers an approval for each terminal for 10 minutes of inactivity.

Every request is also written to a log, including requests that showed no card:

```sh
tail -f ~/.local/state/op-wrapper.log
```

## 4. Say why your script asks (optional)

Add one line to a script before it calls `op`:

```sh
export OPREAD_MESSAGE='Docker Hub login, to pull an image'
```

The card then shows it as `Reason`. Do not put secrets in it.

## Settings (optional)

All files are in `~/.config/op-wrapper/`:

| File | What it does |
| --- | --- |
| `names` | One `ID NAME` pair per line. Shows names instead of 26-character IDs. |
| `overlay.ini` | Width, position, row order, row names, hidden rows, and wording. Start from `python3 ~/.local/share/1password-op-wrapper/lib/overlay.py --print-config`. |
| `overlay.css` | Colors and fonts. |
| `label` | Turns on a short text inside the 1Password prompt for `op read`. Holds a template such as `{request} for {command}`. An empty file uses the default: the secret, the command, and who asks. Every such read then needs its own approval. See the [README](README.md#short-text-in-the-1password-prompt). |
| `message-hook` | Your own executable. It replaces the built-in rows; each `Label: value` line it prints becomes a row. |

To see a change: `/usr/bin/python3 ~/.local/share/1password-op-wrapper/lib/overlay.py --preview`

To skip the card once: `OPREAD_OVERLAY=0 op ...`

## Update or remove

```sh
git -C ~/.local/share/1password-op-wrapper pull    # update
rm ~/bin/op                                        # remove, then open a new terminal
```

If the installer kept a backup, you can move it back to `~/bin/op`.

## Problems

| What you see | What to do |
| --- | --- |
| No card, and nothing new in the log | `type op` prints `/usr/bin/op`: fix `PATH` as in step 2. A service or cron job has its own `PATH`. |
| A line in the log but no card | The request finished within two seconds, or there is no desktop session. |
| `Config error` or `Style error` in the card | Fix `overlay.ini` or `overlay.css`. |
| `cannot find the 1Password CLI` | Set `OPREAD_OP` to the path of the real `op`. |

## What it does not do

The card is information, not protection. 1Password approves a terminal session, not one item: after you approve, other `op` calls from that terminal run without asking. A program can also call `/usr/bin/op` directly, and then no card appears.
