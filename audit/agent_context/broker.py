import argparse
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(["git", "-C", str(HERE.parents[1]), *args])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("session", type=Path)
    parser.add_argument("op", choices=["start", "files", "search", "read", "submit"])
    parser.add_argument("target", nargs="?", default="")
    parser.add_argument("first", nargs="?", type=int, default=1)
    parser.add_argument("last", nargs="?", type=int, default=160)
    args = parser.parse_args()
    cfg = json.loads((args.session / "session.json").read_text(encoding="utf-8-sig"))
    rev = cfg["revision"]
    files = git("ls-tree", "-rz", "--name-only", rev).decode().split("\0")[:-1]
    opened = []
    if args.op == "start":
        opened = ["AGENTS.md"]
        output = cfg["task"] + "\n\n项目根指令\n" + git("show", rev + ":AGENTS.md").decode()
    elif args.op == "files":
        output = "\n".join(p for p in files if args.target.casefold() in p.casefold())[:16000]
    elif args.op == "search":
        result = subprocess.run(["git", "-C", str(HERE.parents[1]), "grep", "-n", "-I", "-F", "-e", args.target, rev, "--"], capture_output=True)
        if result.returncode not in (0, 1):
            raise RuntimeError("search failed")
        output = "\n".join(line.removeprefix(rev + ":") for line in result.stdout.decode("utf8","replace").splitlines()[:60])[:14000]
    elif args.op == "read":
        if args.target not in files or args.first < 1 or args.last < args.first:
            raise SystemExit("unknown path or invalid range")
        lines = git("show", rev + ":" + args.target).decode().splitlines()
        opened = [args.target]
        output = "\n".join(lines[args.first-1:min(args.last,args.first+239)])[:24000]
    else:
        import sys
        output = sys.stdin.read().strip()
        (args.session / "answer.diff").write_text(output+"\n", encoding="utf-8")
    event = {"op":args.op, "target":args.target, "first":args.first, "last":args.last, "opened":opened, "output":output}
    with (args.session / "transcript.jsonl").open("a",encoding="utf8") as log:
        log.write(json.dumps(event, ensure_ascii=False)+"\n")
    print(output if args.op != "submit" else "received")


if __name__ == "__main__":
    main()
