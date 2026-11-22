"""Build the deployable zip: build/app-<git short SHA>.zip

    python -m scripts.package          # service zip
    python -m scripts.package tools    # build/tools.zip for the payment Lambdas

The zip is reproducible: the same files always give byte-identical zips
(fixed timestamps, sorted order, fixed permissions). So packaging the same
commit on any laptop gives the same checksum, and `make upload` can tell a
harmless rebuild apart from a real conflict.

Contents (contract): service/, agent/, state/, deploy/, requirements.txt.
No tests, no secrets, no __pycache__.
"""

import os
import subprocess
import sys
import zipfile

PACKAGE_PATHS = ["service", "agent", "state", "tools", "deploy", "requirements.txt"]
TOOLS_PATHS = ["tools", "state"]      # Lambda zip: handler = tools.<name>.handler (infra/lambdas.tf)
FIXED_TIME = (2020, 1, 1, 0, 0, 0)   # every entry gets this timestamp


def git_version(cwd="."):
    """Short SHA of HEAD, or None when there is no commit (or no git)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=cwd,
                             capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def files_to_package(root=".", paths=PACKAGE_PATHS):
    """Relative paths (with '/') of every file that goes into the zip, sorted."""
    found = []
    for top in paths:
        full = os.path.join(root, top)
        if os.path.isfile(full):
            found.append(top)
        for dirpath, dirnames, filenames in os.walk(full):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                if not name.endswith(".pyc"):
                    rel = os.path.relpath(os.path.join(dirpath, name), root)
                    found.append(rel.replace(os.sep, "/"))
    return sorted(found)


def build_zip(zip_path, root=".", paths=PACKAGE_PATHS):
    os.makedirs(os.path.dirname(zip_path) or ".", exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files_to_package(root, paths):
            info = zipfile.ZipInfo(rel, date_time=FIXED_TIME)
            mode = 0o755 if rel.endswith(".sh") else 0o644
            info.external_attr = (0o100000 | mode) << 16   # regular file + permissions
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(os.path.join(root, rel), "rb") as f:
                data = f.read()
            if b"\0" not in data:
                # Text file: normalize Windows line endings so a Windows build equals
                # a Linux build (and bootstrap.sh still runs under bash).
                data = data.replace(b"\r\n", b"\n")
            z.writestr(info, data)
    return zip_path


def main():
    if sys.argv[1:] == ["tools"]:
        print(f"Built {build_zip('build/tools.zip', paths=TOOLS_PATHS)}")
        return 0
    version = git_version() or "dev"
    path = build_zip(f"build/app-{version}.zip")
    print(f"Built {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
