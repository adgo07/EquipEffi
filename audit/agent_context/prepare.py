"""Recreate the original full and minimal Git trees and a fresh set of broker tickets."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads(Path(__file__).with_name("preregistration.json").read_text(encoding="utf-8-sig"))


def prepare(destination):
    destination.mkdir(parents=True, exist_ok=False)
    base = CONFIG["baseline"]
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        def git(*args, data=None):
            return subprocess.check_output(["git", "-C", str(ROOT), *args], input=data, env=env).strip()
        git("read-tree", base)
        names = git("ls-tree", "-rz", "--name-only", base).split(b"\0")
        deleted = [p for p in names if p.lower().endswith(b".md")]
        git("update-index", "--force-remove", "-z", "--stdin", data=b"\0".join(deleted)+b"\0")
        blob = git("hash-object", "-w", "--stdin", data=(CONFIG["minimal"]+"\n").encode()).decode()
        git("update-index", "--add", "--cacheinfo", "100644", blob, "AGENTS.md")
        tree = git("write-tree").decode()
        revision = git("commit-tree", tree, "-p", base, "-m", "Materialize minimal instruction condition").decode()
    for ticket, group in CONFIG["assignment"].items():
        session = destination / ticket
        session.mkdir()
        (session / "session.json").write_text(json.dumps({
            "task": CONFIG["task"], "revision": base if group == "A" else revision
        }, ensure_ascii=False), encoding="utf-8")
    print(tree)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    prepare(parser.parse_args().destination)
