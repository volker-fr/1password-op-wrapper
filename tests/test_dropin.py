import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lib import dropin  # noqa: E402


class DescribeTests(unittest.TestCase):
    def test_operations(self):
        for command, expected in (
            ("read --account a op://v/item/section/key -n", "READ SECRET: item > section/key (vault v)"),
            ("item get Name --vault v --fields password", "READ ITEM Name (vault v)"),
            ("item list --vault=v", "LIST ITEMS (names only) (vault v)"),
            ("vault list", "LIST VAULTS (names only)"),
            ("item delete Name --archive", "ARCHIVE Name"),
            ("item delete Name", "DELETE Name"),
            ("item create --title T password=hunter2", "CREATE ITEM"),
            ("item edit Name password=hunter2", "CHANGE ITEM Name"),
            ("run -- /usr/bin/make test --token=hunter2", "GIVE SECRETS TO make test"),
            ("inject -i in -o out", "FILL SECRETS INTO A TEMPLATE"),
            ("whoami", "WHOAMI"),
        ):
            with self.subTest(command=command):
                self.assertEqual(dropin.describe(command.split()), expected)

    def test_run_lists_the_references_of_an_env_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as file:
            file.write('A="op://v/item/key"\nB=op://v/other/key\nC=plain-secret\n')
            file.flush()
            self.assertEqual(dropin.describe(["run", "--env-file", file.name, "--", "make"]),
                             "GIVE SECRETS TO make: item > key, other > key")


class CallerMessageTests(unittest.TestCase):
    def test_command_paths_are_short_and_secrets_masked(self):
        typed = "/usr/bin/aws -C /a/b/project/ ./x/run.py token=hunter2 https://h/a/b op://v/i/f a/b"
        # The shape of a command line started by Claude Code. The nearest one is used.
        shell = f"# shell-snapshots eval '{typed}' < /dev/null\n\"{ROOT}/examples/caller-message\"\ntrue"
        output = subprocess.run(["bash", "-c", shell], env={"PATH": os.defpath, "HOME": "/nonexistent"},
                                capture_output=True, text=True, timeout=30).stdout
        self.assertEqual(output.splitlines()[0],
                         "Command: aws -C project run.py token=*** https://h/a/b op://v/i/f a/b")


class LabelTests(unittest.TestCase):
    def test_only_plain_reads_are_labeled(self):
        for command, expected in (
            ("read op://v/i/f", ("op://v/i/f", None, False)),
            ("read --account a --no-newline op://v/i/f", ("op://v/i/f", "a", True)),
            ("read op://v/i/f -n --account=a", ("op://v/i/f", "a", True)),
            ("read op://v/i/f --out-file x", None),
            ("read op://v/i/f op://v/i/g", None),
            ("read", None),
            ("item get x", None),
        ):
            with self.subTest(command=command):
                self.assertEqual(dropin.labeled_read(command.split()), expected)


class ExecTests(unittest.TestCase):
    """Run the real script against a fake op, without a display."""

    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.op = Path(self.home.name, "real-op")
        self.op.write_text('#!/bin/sh\necho "$$ $# $2"\ncat\nexit 7\n')
        self.op.chmod(0o700)
        self.env = {"PATH": os.defpath, "HOME": self.home.name, "XDG_RUNTIME_DIR": self.home.name,
                    "OPREAD_OP": str(self.op), "OPREAD_MESSAGE": "why"}
        self.log = Path(self.home.name, ".local/state/op-wrapper.log")
        self.log.parent.mkdir(parents=True)

    def run_op(self, *args, **env):
        process = subprocess.Popen([str(ROOT / "drop-in/op"), *args], env={**self.env, **env}, text=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        output, errors = process.communicate("input", timeout=30)
        return process.pid, output, errors, process.returncode

    def test_becomes_the_real_op(self):
        pid, output, errors, status = self.run_op("read", "op://v/my item/key")
        self.assertEqual((output, errors, status), (f"{pid} 2 op://v/my item/key\ninput", "", 7))
        self.assertRegex(self.log.read_text(), r"READ SECRET: my item > key \(vault v\) \| why \| Command: .* \| Started by: ")

    def test_stays_out_of_the_way(self):
        for args, env in ((["--version"], {}), (["read", "x"], {"_OPREAD_NESTED": "1"}), (["read", "x"], {"OPREAD_OVERLAY": "0"})):
            with self.subTest(args=args, env=env):
                self.assertEqual(self.run_op(*args, **env)[3], 7)
                self.assertFalse(self.log.exists())

    def test_label_without_a_display_uses_the_plain_op(self):
        self.assertEqual(self.run_op("read", "op://v/i/f", OPREAD_LABEL="{request}")[2:], ("", 7))

    def test_broken_setup_does_not_stop_op(self):
        started = time.monotonic()
        result = self.run_op("read", "op://v/i/f", OPREAD_LOG="/nonexistent/log", OPREAD_NAMES="/nonexistent",
                             OPREAD_MESSAGE_HOOK="/nonexistent", XDG_RUNTIME_DIR="/nonexistent")
        self.assertEqual(result[2:], ("", 7))
        self.assertLess(time.monotonic() - started, 10)

    def test_finds_op_behind_scripts_on_path(self):
        folders = [Path(self.home.name, name) for name in ("wrapper", "real")]
        for folder, content in zip(folders, (b"#!/bin/sh\n", b"\x7fELF")):
            folder.mkdir()
            Path(folder, "op").write_bytes(content)
            Path(folder, "op").chmod(0o700)
        env = {"PATH": os.pathsep.join(map(str, folders))}
        self.assertEqual(dropin.find_real_op(env), str(folders[1] / "op"))
        self.assertIsNone(dropin.find_real_op({"PATH": str(folders[0])}))


if __name__ == "__main__":
    unittest.main()
