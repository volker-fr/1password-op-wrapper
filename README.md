# op-wrapper.py

`op-wrapper.py` closes the gap left by 1Password's `op read` authorization prompt: it does not show which item or field is being requested. The wrapper adds that context, plus an optional reason, to the requesting application's label. This is a visual aid, not a limit on what an approval can access.

Requests for more context in CLI approval prompts have appeared in the [1Password community](https://www.1password.community/developers-69/add-more-detail-to-cli-access-request-modal-24695), with a similar [item-specific approval request dating to 2022](https://www.reddit.com/r/1Password/comments/tgn2r5/).

The wrapper is most useful for scripts and LLM agents, where the approval prompt can show what is being requested, such as an item or field, and why if a reason is supplied. For interactive use, running `op` directly can reuse an existing CLI authorization. The wrapper may prompt again even when the same command would run without a prompt in your terminal.

## Quick start

Requirements: Linux with a graphical session, Python 3, GTK 3 Python bindings (`gi`), and the 1Password CLI on `PATH`.

```sh
make check
./op-wrapper.py 'op://private/password-item/key'
./op-wrapper.py 'op://private/password-item/key' 'provided reason for request'
./op-wrapper.py item get 'password-item' --vault private --reason 'backup'
./op-wrapper.py item list --vault private --reason 'inventory'
./op-wrapper.py vault list --account my-account
./op-wrapper.py account list
```

Field reads label the request with the item path, for example `password-item/key`. Whole-item and list requests use labels such as `WHOLE ITEM: password-item: backup` and `LIST ITEMS: inventory`. Labels omit vault and account selectors and append the reason when supplied. Prompt appearance can vary by desktop and 1Password version. Listing locally configured accounts and reusing an authorized session may complete without a prompt.

`item get` requires `--vault` and retrieves every field in the item. `item list` returns item summaries and excludes archived items by default, subject to the CLI environment. Both accept `--account`, as does `vault list`. `account list` only accepts `--reason`. These commands validate the JSON response and write its original bytes to stdout.

## On-screen overlay

Set `OPREAD_OVERLAY=1` to also show the full request, including its vault, and the reason in a card at the top of the screen. It helps when the prompt cuts off a long label:

```sh
OPREAD_OVERLAY=1 ./op-wrapper.py 'op://private/password-item/key' 'provided reason for request'
```

Each `Label: value` line of the reason becomes its own row. The card appears when a request is still pending after two seconds, so requests that need no approval normally do not show it. It closes when the request ends, never takes keyboard focus, and hides when clicked. It needs X11 or XWayland; if it cannot start, the request continues without it. The Python functions read the variable from `env`, or from the process environment when `env` is omitted.

### Change how the overlay looks

Put `overlay.ini` and `overlay.css` in `~/.config/op-wrapper`, or in the folder named by `OPREAD_OVERLAY_CONFIG`. `overlay.ini` sets the width, position, row order, row names, hidden rows, and title wording. `overlay.css` is GTK CSS with the classes `title`, `key`, and `value`. Each value also has a class named after its row, such as `command` or `claude-session`.

```sh
mkdir -p ~/.config/op-wrapper
python3 lib/overlay.py --print-config > ~/.config/op-wrapper/overlay.ini
echo 'window { background: #1e293b; } label { color: #f8fafc; }' > ~/.config/op-wrapper/overlay.css
python3 lib/overlay.py --preview
```

A mistake in either file is shown as an extra row, and the request is still displayed.

## Python usage

With the repository on Python's import path, call from the main thread or a worker thread:

```python
from lib.opread import OpreadError, get_item, list_accounts, list_items, list_vaults, read

try:
    credential = read("op://private/password-item/key", "provided reason for request")
except OpreadError as error:
    print(f"Read failed with status {error.returncode}")
```

`read` returns the exact credential bytes on success and raises `OpreadError` with a `returncode` on failure. The optional keyword-only `env` mapping replaces the inherited environment, as with `subprocess`; it is copied once per call. If omitted, the current process environment is copied once. Include any required `PATH`, display, and 1Password configuration variables. A missing `PATH` uses the system default search path. Concurrent calls can use separate account or configuration settings without changing the process environment, but this does not isolate or alter 1Password sessions.

The Python APIs suppress subprocess stderr and write no library-controlled diagnostics or credential output to the caller's stdout or stderr. Ordinary exceptions during a read become `OpreadError` with a status, a fixed message, and an optional `diagnostic` drawn from a fixed set of safe messages. Invalid timeout values raise `ValueError` with a fixed message. These exceptions have no chained causes or contexts, and ordinary tracebacks omit the internal frames where the failure occurred. This guarantee covers diagnostics controlled by the library after function entry. Caller source lines, callback output, debugger locals, and argument-binding errors can still expose caller-supplied data. Process-control exceptions such as `KeyboardInterrupt` and `SystemExit` propagate to the caller with their original tracebacks. The CLI continues to report diagnostics on stderr, including subprocess stderr for legacy field reads. Whole-item and list commands show safe GTK setup diagnostics from the GUI helper and discard subprocess stderr.

The Python APIs accept keyword-only `timeout` and `cancel` (an Event-compatible object with `is_set()`). A timeout is a nonnegative number of seconds that yields a finite floating-point deadline. `None` means no total deadline. A zero timeout expires immediately. `OpreadTimeoutError` and `OpreadCancelledError` subclass `OpreadError`, with statuses 124 and 130. Cancellation wins if both controls are observed together. A single monotonic deadline covers CLI identity probes, helper setup, execution, and collection. Probes also have their own three-second maximum. Controls are rechecked after parsing and cleanup before a successful result is returned; an existing failure retains its status.

```python
from threading import Event

cancel = Event()  # Another thread can call cancel.set().
item = get_item("item name or ID", "backup", vault="vault name or ID",
                account="account name or ID", timeout=60, cancel=cancel)
items = list_items("inventory", vault="vault name or ID", timeout=60)
vaults = list_vaults(account="account name or ID", timeout=60)
accounts = list_accounts(timeout=60)
```

`get_item` returns a `dict` and the three list functions return lists of dicts. All four run their corresponding read-only `op` subcommands with `--format json` and parse the response once after strict UTF-8 decoding. Validation rejects unexpected response shapes, NaN, and Infinity. An explicit account overrides `OP_ACCOUNT` in the copied environment for the call. Item, vault, and account selectors must be nonempty, at most 4096 UTF-8 bytes, contain no control characters, and start with a character other than `-`.

Python callers own process signal handling and cancellation. `Future.cancel()` cannot stop a read that is already running. Normal exceptions clean up the helper, but an abrupt default SIGTERM or SIGHUP can terminate the process before cleanup. The CLI manages these signals itself, preserving its interrupt statuses and restoring previous handlers.

Cleanup sends TERM then KILL to each acquired helper/probe process group and shares one total five-second cleanup allowance across the call. Leader exit is monitored separately from pipe EOF so inherited pipes cannot cause an unlimited wait. Abandoned pipes are closed and incomplete output is rejected. Descendants that escape the process group cannot be killed through that group; retained pipes still have a bounded drain. Blocking operating-system calls (including process creation and filesystem operations) can delay observation of controls, so the timeout is cooperative rather than a hard wall-clock guarantee.

The CLI buffers the complete credential in memory and writes it to standard output only after a successful read; partial output from a failed read is suppressed. Large credentials therefore require corresponding memory. A later output write failure can still leave a partial write.

## Messages from your scripts

A script can add its own text to the label without changing the command that reads the secret. The variable is inherited, so it also reaches calls made by other tools the script starts:

```sh
export OPREAD_MESSAGE='nightly backup, step 2'
./op-wrapper.py 'op://private/password-item/key' 'read the bucket key'
# password-item/key: read the bucket key | nightly backup, step 2
```

To compute the text for every request, set `OPREAD_MESSAGE_HOOK` to the absolute path of an executable. Each line it prints is added after `OPREAD_MESSAGE`. [`examples/caller-message`](examples/caller-message) reports the Claude Code, tmux, Zellij, or screen session, the calling scripts, the command, and the folder. It masks values that look like secrets in the command, such as `token=...`, but cannot recognize every secret:

```sh
export OPREAD_MESSAGE_HOOK="$PWD/examples/caller-message"
```

Each source adds at most eight lines of 300 characters, and control and invisible formatting characters are removed. A hook that fails, or runs longer than two seconds, adds nothing and the request continues. The hook runs with your permissions before each request. The text is a claim by the caller, not a verified identity, and like the reason it appears in process and desktop metadata, so do not put secrets in it. The Python functions read both variables from `env`, or from the process environment when `env` is omitted.

## Prompt comparison

Screenshots use made-up references (`op://private/item/key` for `op read` and `op://private/password-item/key` for `opread`); the vault name was replaced with “YourVaultName” and the account icon removed for privacy. Both prompts were dismissed without approval.

| `op read` | `opread` with a reason |
| --- | --- |
| ![Plain op read prompt](docs/images/op-read-prompt.png) | ![opread prompt showing password-item/key: provided reason for request](docs/images/opread-prompt.png) |

## One request at a time

Several scripts or agents can ask at once, and it is then hard to tell which prompt belongs to which request. Set `OPREAD_QUEUE=1` to make a request wait until earlier queued requests by the same user are finished. Waiting counts toward `timeout` and can be cancelled. The CLI has no timeout and waits until its turn. Only callers that set the variable wait for each other.

## Limits

- The label provides context only. It does not restrict an approval to an item or field. 1Password controls authorization scope and session reuse; see [CLI app integration security](https://www.1password.dev/cli/app-integration-security).
- `op-wrapper.py` supports field reads and the four JSON commands shown above. Each command accepts only its documented arguments. A reason must be 1–128 UTF-8 bytes and must not start with `-` or be `.` or `..`.
- The item path and reason appear in process and desktop metadata. Do not put secrets in either.
- The GUI helper uses a transparent, undecorated window in the graphical session. It uses X11 or XWayland when `DISPLAY` is set, because 1Password on GNOME Wayland did not show the label of a native Wayland window. `GDK_BACKEND=wayland` restores the Wayland window, which has been exercised on Sway.
- `make check` probes the CLI and runtime without reading credentials. `make test` runs offline tests.

## Names instead of IDs

Scripts often use references such as `op://vault/<26-character ID>/<ID>`, which say nothing in a prompt. Point `OPREAD_NAMES` at a file with one `ID NAME` pair per line to show names in the label:

```
abcdefghijklmnopqrstuvwxyz Docker Hub
```

`op` still receives the original reference. The names are only as correct as the file, and like the rest of the label they appear in process and desktop metadata. A missing file changes nothing.

## TODO

- [ ] Explore making the helper window less visible (hidden, floating, or 1×1), or document window-manager support.

  Setting `set_resizable(False)` was observed to make 1Password show `footclient` instead of the requested description. The helper leaves resizing enabled; the underlying mechanism is not confirmed.
- [ ] Consider detecting and showing the original calling client (for example, Codex) without the message hook.
- [ ] Test and adjust for macOS.
- [ ] Support existing `op` flags and options.

## Request log

Set `OPREAD_LOG` to a file path to append the time, process ID, and label of every request, whether or not it is approved. The file is created readable only by you. It never contains the secret, but it does contain item paths and reasons. If it cannot be written, the request continues.

## How it works

- Validates the reference or selectors and optional reason and checks the `op` executable on `PATH`.
- Starts a temporary GTK helper with the request label as its window and application identity. The executable uses a filesystem-safe, length-limited name.
- Runs the fixed `op` command as the helper's child, closes the window 300 ms later, forwards output and exit status, and removes the temporary helper afterward. The prompt label with delayed closure still needs verification.

## Drop-in `op`

`drop-in/op` can take the place of `op` for existing scripts and tools, which then need no changes. It shows the overlay and then becomes the real `op`, so every flag, stdin, output, exit status, and session reuse work as usual. The 1Password prompt keeps its usual text. [INSTALL.md](INSTALL.md) has the setup steps.

With the drop-in, the overlay is on and requests wait for each other without further settings. `OPREAD_OVERLAY=0` turns it off. `OPREAD_MESSAGE_HOOK`, `OPREAD_NAMES`, and `OPREAD_LOG` default to `~/.config/op-wrapper/message-hook` (or `examples/caller-message`), `~/.config/op-wrapper/names`, and `~/.local/state/op-wrapper.log`.

### Short text in the 1Password prompt

`OPREAD_LABEL` is a template for the prompt, while the overlay and the log keep the full text. The default says which secret, for which command, and who asks, for example `Docker Hub/credential | docker pull alpine | Builder role cleanup`:

```
{request} | {command|reason} | {claude_session|agent_manager|tmux|zellij|screen|started_by|script}
```

 `op-wrapper.py` uses the default when the overlay is on.

The fields are `request`, `reason`, and one for each `Label: value` line of the message, in lower case with underscores: `script`, `command`, `folder`, `claude_session`, `agent_manager`, `tmux`. `{a|b}` is the first one that has a value. A field without a value is left out. Each field except `request` is cut at 50 characters, and the whole text at 160.

The drop-in uses it for `op read` when `OPREAD_LABEL` is set or the file `~/.config/op-wrapper/label` exists. The file contains the template; an empty file means the default. Only `--account` and `--no-newline` are supported there. Other commands and flags show the overlay only. The label needs a brief invisible window in its own session for each read. 1Password approves per session, so **every labeled read asks for approval**, even right after another one. Without the label, reads from one terminal session can share an approval.

## Flag reference

This comparison uses the help output from 1Password CLI 2.41.1.

| Operation | Options accepted by the wrapper | Native command options rejected by the wrapper |
| --- | --- | --- |
| Field read (`REF [REASON]`) | Optional final positional reason | `--file-mode`, `-f` / `--force`, `-n` / `--no-newline`, `-o` / `--out-file` |
| `item get ITEM` | Required `--vault VAULT`, optional `--account ACCOUNT` and `--reason REASON` | `--fields`, `--include-archive`, `--otp`, `--reveal`, `--share-link` |
| `item list` | Optional `--vault VAULT`, `--account ACCOUNT`, and `--reason REASON` | `--categories`, `--favorite`, `--include-archive`, `--long`, `--tags` |
| `vault list` | Optional `--account ACCOUNT` and `--reason REASON` | `--group`, `--permission`, `--user` |
| `account list` | Optional `--reason REASON` | No additional native command options |

The wrapper handles `-h` / `--help` itself. When supplying `--reason REASON`, put it last.

The wrapper adds `--format json` internally for `item get` and all three list commands. Passing `--json`, `--format json`, or `--format=json` to the wrapper is unsupported. Field reads return the field bytes.

Other unsupported global `op` flags are `--cache`, `--config`, `--debug`, `--encoding`, `--iso-timestamps`, `--no-color`, `--session`, and `-v` / `--version`. Use `--account` only on the commands listed above.

Unsupported flags cause the wrapper to exit with status 2. For structured commands, the wrapper checks native help only after an otherwise valid command has an unknown flag; if help identifies the flag, it names it as unsupported. Help failures and unknown flags use a generic error. Field reads retain their existing error path without a help lookup.
