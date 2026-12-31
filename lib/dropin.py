"""Drop-in replacement for op: show what is requested, then become the real op.

The real op replaces this process, so arguments, stdin, output, exit status, and the terminal session that
1Password approves all stay the same. The prompt itself keeps its usual text, and the request is described
by the overlay. Everything before the exec is best effort.

With a label template, a plain "op read" goes through opread.py instead, which also puts a short text in the prompt.
"""
import os
import re
import signal
import sys
import time

from lib import opread

CONFIG = os.path.expanduser("~/.config/op-wrapper")
EXAMPLE_HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "caller-message")
QUEUE_TIMEOUT = 120
# Flags whose next argument is a value and not part of the operation.
VALUE_FLAGS = {
    "--account", "--category", "--categories", "--config", "--encoding", "--fields", "--file-mode", "--format",
    "--group", "--in-file", "--out-file", "--output", "--permission", "--session", "--tags", "--template",
    "--title", "--user", "-i", "-o",
}


def find_real_op(env):
    """Return the 1Password CLI. Scripts on PATH are skipped: they are this wrapper or another one."""
    if env.get("OPREAD_OP"):
        return env["OPREAD_OP"]
    for folder in env.get("PATH", os.defpath).split(os.pathsep):
        path = os.path.join(folder, "op")
        if os.path.isfile(path) and os.access(path, os.X_OK):
            try:
                with open(path, "rb") as file:
                    if file.read(2) != b"#!":
                        return path
            except OSError:
                return path  # Some installations make op executable but not readable.
    return None


def readable_reference(reference):
    """op://vault/item/field -> ("item > field", "vault")"""
    vault, _, path = reference[len("op://"):].partition("/")
    return path.replace("/", " > ", 1), vault


def env_file_references(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            found = re.findall(r"op://[^\"'\s#][^\"'\n]*", file.read())
    except OSError:
        return []
    return sorted({reference.strip() for reference in found})


def describe(args):
    """Say in words what an op command does. Values assigned with NAME=VALUE are never included."""
    words, vault, command, archive, references = [], "", [], False, []
    remaining = iter(args)
    for arg in remaining:
        name, has_value, value = arg.partition("=")
        if arg == "--":
            command = list(remaining)
        elif name in ("--vault", "--env-file"):
            value = value if has_value else next(remaining, "")
            if name == "--vault":
                vault = value
            else:
                references += env_file_references(value)
        elif arg in VALUE_FLAGS:
            next(remaining, None)
        elif arg == "--archive":
            archive = True
        elif not arg.startswith("-") and (not has_value or arg.startswith("op://")):
            words.append(arg)
    noun, verb, target = (words + ["", ""])[0], (words + ["", ""])[1], " ".join(words[2:])
    if noun == "read":
        text, vault = readable_reference(verb) if verb.startswith("op://") else (verb, vault)
        text = "READ SECRET: " + text
    elif noun == "run":
        text = "GIVE SECRETS TO " + " ".join(os.path.basename(word) for word in command[:2] if "=" not in word)
        if references:
            text += ": " + ", ".join(readable_reference(reference)[0] for reference in references)
    elif noun == "inject":
        text = "FILL SECRETS INTO A TEMPLATE"
    elif noun in ("item", "document") and verb == "get":
        text = "READ ITEM " + target
    elif noun in ("item", "vault", "document") and verb == "list":
        text = f"LIST {noun.upper()}S (names only)"
    elif noun in ("item", "document") and verb == "delete":
        text = ("ARCHIVE " if archive else "DELETE ") + target
    elif noun in ("item", "document") and verb == "create":
        text = "CREATE ITEM"
    elif noun in ("item", "document") and verb == "edit":
        text = "CHANGE ITEM " + target
    else:
        text = " ".join(words).upper()
    text += f" (vault {vault})" if vault else ""
    return "".join(character for character in text if character.isprintable())


def start_overlay(title, text, queue):
    """Start the card detached: a child of op would look like the command started by "op run"."""
    op = os.getpid()
    child = os.fork()
    if child:
        os.waitpid(child, 0)
        return
    try:
        if os.fork():
            os._exit(0)
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for descriptor in range(3):
            os.dup2(null, descriptor)
        os.set_inheritable(queue, True)  # The next request waits until the card is gone.
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlay.py")
        os.execv(sys.executable, [sys.executable, "-I", script, "--watch", str(op), title, text])
    finally:
        os._exit(1)


def set_defaults(env):
    hook = os.path.join(CONFIG, "message-hook")
    env.setdefault("OPREAD_NAMES", os.path.join(CONFIG, "names"))
    env.setdefault("OPREAD_MESSAGE_HOOK", hook if os.access(hook, os.X_OK) else EXAMPLE_HOOK)
    env.setdefault("OPREAD_LOG", os.path.expanduser("~/.local/state/op-wrapper.log"))


def announce(args, env):
    set_defaults(env)
    context = opread._ReadContext()
    messages = opread._caller_messages(env, context)
    title = opread.named(describe(args), env)
    opread.log_request("\n".join([title, *messages]), env)
    context.deadline = time.monotonic() + QUEUE_TIMEOUT
    try:
        context.wait_turn(env)
    except opread.OpreadTimeoutError:
        pass  # Show the request anyway.
    start_overlay(title, "\n".join(messages), context.queue)


def labeled_read(args):
    """Return (reference, account, no_newline) if opread.py supports this command, else None."""
    if args[:1] != ["read"]:
        return None
    references, account, no_newline = [], None, False
    remaining = iter(args[1:])
    for arg in remaining:
        if arg == "--account":
            account = next(remaining, None)
        elif arg.startswith("--account="):
            account = arg.partition("=")[2]
        elif arg in ("-n", "--no-newline"):
            no_newline = True
        elif arg.startswith("op://"):
            references.append(arg)
        else:
            return None
    return (references[0], account, no_newline) if len(references) == 1 else None


def label_template(env):
    """The template if labeled prompts are on: OPREAD_LABEL, or the label file. An empty file means the default."""
    if "OPREAD_LABEL" in env:
        return env["OPREAD_LABEL"] or None
    try:
        with open(os.path.join(CONFIG, "label"), encoding="utf-8") as file:
            return file.read().strip() or opread.DEFAULT_LABEL
    except (OSError, ValueError):
        return None


def read_with_label(request, template, real):
    """Run the read through the labeled prompt. Return the exit status, or None to use the plain op."""
    reference, account, no_newline = request
    if os.path.basename(real) != "op" or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    before = dict(os.environ)
    set_defaults(os.environ)
    os.environ.update(OPREAD_OVERLAY="1", OPREAD_QUEUE="1", OPREAD_LABEL=template,
                      PATH=os.path.dirname(real) + os.pathsep + os.environ.get("PATH", os.defpath))
    if account:
        os.environ["OP_ACCOUNT"] = account
    if no_newline:
        os.environ["_OPREAD_NO_NEWLINE"] = "1"
    try:
        output = opread._cli_read(reference)
    except opread.OpreadError as error:
        # These come from the wrapper (bad setup, no GTK, no display). op itself fails with 1.
        if error.returncode not in (2, 69, 70):
            return error.returncode
        os.environ.clear()
        os.environ.update(before)
        return None
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    return 0


def wants_card(args, env):
    own = args[:args.index("--")] if "--" in args else args
    return (bool(own) and own[0] != "completion" and env.get("OPREAD_OVERLAY") != "0"
            and not {"--help", "-h", "--version", "-v"} & set(own))


def main():
    args = sys.argv[1:]
    real = find_real_op(os.environ)
    if real is None:
        print("op: cannot find the 1Password CLI on PATH; set OPREAD_OP to its path", file=sys.stderr)
        return 127
    # Set by opread.py, which already describes the request itself.
    nested = os.environ.pop("_OPREAD_NESTED", None)
    if not nested and wants_card(args, os.environ):
        request, template = labeled_read(args), label_template(os.environ)
        try:
            if request and template:
                status = read_with_label(request, template, real)
                if status is not None:
                    return status
            announce(args, dict(os.environ))
        except BrokenPipeError:
            opread.neutralize_stdout()
            return 141
        except KeyboardInterrupt:
            return 130
        except Exception:
            pass
    # Python ignores these signals, and an ignored signal stays ignored after exec.
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    os.execv(real, [real, *args])
