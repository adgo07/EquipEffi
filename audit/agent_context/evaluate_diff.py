"""Apply a participant's unmodified patch to pristine tracked bytes and run probes."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BASE = json.loads(Path(__file__).with_name("preregistration.json").read_text(encoding="utf-8-sig"))["baseline"]


def evaluate(patch):
    with tempfile.TemporaryDirectory() as d:
        tree = Path(d)
        with zipfile.ZipFile(io.BytesIO(subprocess.check_output(
                ["git", "-C", str(ROOT), "-c", "core.autocrlf=false", "archive", "--format=zip", BASE]))) as z:
            z.extractall(tree)
        # Normalise checkout line endings on Windows as git apply does in a checkout.
        subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
        payload = (json.loads(patch.read_text(encoding="utf-8-sig"))["patch"].encode()
                   if patch.suffix == ".json" else patch.read_bytes())
        run = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "-"], input=payload,
                             cwd=tree, capture_output=True)
        if run.returncode:
            return {"apply": False, "diagnostic":run.stderr.decode("utf8", "replace"), "points":0}
        env = dict(os.environ, PYTHONPATH=str(tree / "src"), PYTHONUTF8="1")
        subprocess.run([sys.executable, "-m", "compileall", "-q", str(tree / "src")], cwd=tree, env=env, check=True)
        raw = subprocess.check_output([sys.executable, str(Path(__file__).with_name("probes.py").resolve())], cwd=tree, env=env)
        groups = json.loads(raw)
        return {"apply":True, "compile":True, "groups":groups, "points":sum(x["points"] for x in groups.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("patch", type=Path)
    print(json.dumps(evaluate(parser.parse_args().patch), ensure_ascii=False, indent=2))
