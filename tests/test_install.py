"""Run the standalone installer against local Git and disposable shell profiles."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "install.sh"
BASH = shutil.which("bash")
URL = "https://github.com/CansWang/hcom-conductor.git"


class Install(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="install-")
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.home = base / "home space"
        self.home.mkdir()
        self.bin = self.home / ".local/bin"
        self.tools = base / "tools"
        self.tools.mkdir()
        self.source = base / "source"
        self.source.mkdir()
        for tool in ("git", "tmux", "mkdir", "ln", "readlink", "grep", "timeout", "bash"):
            (self.tools / tool).symlink_to(shutil.which(tool))
        (self.tools / "python3").symlink_to(sys.executable)
        for tool in ("hcom", "claude", "codex"):
            self.fake(tool, 'test "$1" = --version || exit 1\necho version')
        self.env = dict(HOME=str(self.home), SHELL="/bin/bash", PATH=str(self.tools),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0=f"url.{self.source.as_uri()}.insteadOf",
                        GIT_CONFIG_VALUE_0=URL, GIT_ALLOW_PROTOCOL="file",
                        TMPDIR=str(base))
        for module in ("hcom-project", "hco_context.py", "hco_inbox.py", "hco_panel.py", "hco_phase.py"):
            shutil.copy(ROOT / module, self.source)
        shutil.copytree(ROOT / "templates", self.source / "templates")
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=Test",
                     "-c", "user.email=test@example.org", "commit", "-qm", "fixture"]):
            sp.run(["git", *args], cwd=self.source, env=self.env, check=True)

    def fake(self, name, body):
        path = self.tools / name
        path.unlink(missing_ok=True)
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def install(self, *args, fail=False):
        result = sp.run([BASH, "-s", "--", *args], input=SCRIPT.read_text(), cwd=self.home,
                        env=self.env, text=True, capture_output=True, timeout=15)
        msg = result.stdout + result.stderr
        self.assertEqual(result.returncode != 0, fail, msg)
        return msg

    def test_missing_tools(self):
        for tool in ("git", "python3", "tmux", "hcom", "claude", "codex"):
            (self.tools / tool).unlink()
        report = self.install(fail=True)
        for tool in ("git", "python3", "tmux", "hcom", "claude", "codex"):
            self.assertIn(f"{tool} is missing", report)
        self.assertIn("uv tool install hcom", report)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_broken_tools_and_old_python(self):
        self.fake("python3", 'test "$1" = --version || exit 1\necho "Python 3.8"')
        self.fake("codex", "exit 1")
        report = self.install(fail=True)
        self.assertIn("Python 3.9", report)
        self.assertIn("codex --version failed", report)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_check_only(self):
        self.assertIn("Check only", self.install("--check"))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_path_already_present(self):
        self.env["PATH"] += f":{self.bin}/"
        self.install()
        self.assertTrue((self.bin / "hco").is_symlink())
        self.assertFalse((self.home / ".bashrc").exists())

    def test_shell_profiles(self):
        # Use the parent-shell fallback as the installer is a child of Python.
        self.env.update(ZDOTDIR=str(self.home / "z dot"), XDG_CONFIG_HOME=str(self.home / "cfg"))
        for shell, file in (("bash", ".bashrc"), ("zsh", "z dot/.zshrc"),
                            ("fish", "cfg/fish/config.fish"), ("dash", ".profile")):
            with self.subTest(shell=shell):
                self.env["SHELL"] = "/usr/bin/" + shell
                profile = self.home / file
                profile.parent.mkdir(parents=True, exist_ok=True)
                profile.write_text("# preserved")
                self.assertIn(f"Shell: {shell}", self.install())
                self.install()
                text = profile.read_text()
                self.assertTrue(text.startswith("# preserved\n"))
                self.assertEqual(text.count("# HCOM Conductor"), 1)
                self.assertIn("set -gx PATH" if shell == "fish" else "export PATH", text)
                binary = shutil.which(shell)
                if binary:
                    if shell == "fish":
                        cmd = [binary, "--no-config", "-c",
                               'source "$argv[1]"; source "$argv[1]"; string join : $PATH', str(profile)]
                    else:
                        cmd = [binary, "-c", '. "$1"; . "$1"; echo "$PATH"', "test", str(profile)]
                    output = sp.check_output(cmd, env=self.env, text=True).strip()
                    self.assertEqual(output.split(":").count(str(self.bin)), 1)
        self.assertTrue((self.home / ".hco/templates/PLAN.template.md").exists())

    def test_shell_override_and_local_tools(self):
        self.bin.mkdir(parents=True)
        (self.tools / "hcom").rename(self.bin / "hcom")
        self.install("--shell", "zsh")
        self.assertTrue((self.home / ".zshrc").is_file())
        self.assertFalse((self.home / ".bashrc").exists())

    def test_no_profile_edits(self):
        self.install("--no-modify-path")
        self.assertIn("Unknown shell", self.install("--shell", "other"))
        self.assertFalse((self.home / ".bashrc").exists())
        target = self.home / "settings"
        target.write_text("unchanged")
        (self.home / ".bashrc").symlink_to(target)
        self.assertIn("Cannot safely edit", self.install())
        self.assertEqual(target.read_text(), "unchanged")

    def test_conflicts(self):
        self.bin.mkdir(parents=True)
        link = self.bin / "hco"
        link.write_text("existing")
        self.install(fail=True)
        self.assertEqual(link.read_text(), "existing")
        self.assertFalse((self.home / ".hco").exists())
        link.unlink()
        (self.home / ".hco").mkdir()
        self.install(fail=True)
        self.assertFalse(link.exists())
        self.assertFalse((self.home / ".bashrc").exists())
