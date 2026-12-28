"""Run one client in a per-team filesystem. Require Bubblewrap, never fall back."""

import shutil
from pathlib import Path


def executable(name):
    return Path(shutil.which(name) or name).resolve(strict=True)


def command(room, source, args, offline=False):
    root = Path.home()
    cmd = [
        "bwrap",
        "--die-with-parent",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--clearenv",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PATH",
        "/opt/bin:/opt/node/bin:/usr/bin:/bin",
        "--setenv",
        "TMPDIR",
        "/tmp",
    ]
    if offline:
        return cmd + [
            "--unshare-net",
            "--bind",
            str(room / "judge"),
            "/tmp",
            "--chdir",
            "/tmp",
            *args,
        ]
    home = room / "home"
    cmd += [
        "--bind",
        str(room),
        str(room),
        "--bind",
        str(room / "temp"),
        "/tmp",
        "--ro-bind",
        "/etc",
        "/etc",
        "--setenv",
        "HOME",
        str(home),
        "--setenv",
        "USER",
        "benchmark",
        "--setenv",
        "TERM",
        "xterm-256color",
        "--setenv",
        "NO_COLOR",
        "1",
        "--setenv",
        "DISABLE_AUTOUPDATER",
        "1",
        "--setenv",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "1",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--chdir",
        str(room / "repo"),
    ]
    dns = Path("/etc/resolv.conf").resolve()
    if str(dns).startswith("/run/"):
        cmd += ["--ro-bind", str(dns), str(dns)]
    if args[0] in ("codex", "claude"):
        # Standard Node installation or standalone CLI. Do not mount the whole user's home.
        tool = executable(args[0])
        node = executable("node").parent.parent
        if node != Path("/usr") and node != root and (node / "lib/node_modules").is_dir():
            cmd += ["--ro-bind", str(node), "/opt/node"]
        cred = ".codex/auth.json" if args[0] == "codex" else ".claude/.credentials.json"
        if tool.name.endswith(".js"):
            package = tool.parents[1]
            cmd += ["--ro-bind", str(package), "/opt/client"]
            args = ["node", "/opt/client/bin/" + tool.name, *args[1:]]
        else:
            cmd += ["--ro-bind", str(tool), "/opt/bin/" + args[0]]
        cmd += ["--ro-bind", str(root / cred), str(home / cred)]
    else:
        cmd += [
            "--ro-bind",
            str(executable("hcom")),
            "/opt/bin/hcom",
            "--ro-bind",
            str(Path(__file__).with_name("adapter.py")),
            "/opt/adapter.py",
        ]
        for item in ("hcom-project", "hco_context.py", "hco_inbox.py", "templates"):
            cmd += ["--ro-bind", str(source / item), "/opt/hco/" + item]
    return cmd + args
