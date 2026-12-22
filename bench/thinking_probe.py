#!/usr/bin/env python3
"""Do the mod's history cut/pruning work on a model with preserved thinking (Opus 5.6: the API answers 400 or drops
thinking behind an edited history), and does the cut hold on later requests (cw/cr stay small)?

Five short headless turns in a throw-away project with coldSeconds=1, so every turn counts as a cold cache:
read a file, think, continue twice (history edited), then two more turns with the levers off (edited thinking, plain history).
usage: thinking_probe.py [--model claude-opus-5-6] [--lever prune|digest] [--system DIR] [--dir /var/tmp/bench/probe]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import clean_env, transcript_of  # noqa: E402

NO_CODE = " Reason it out yourself, no code and no tools for this part. Answer with one line."
TURNS = ["Read data.txt with the Read tool. Then: how many integers below 1000 are divisible by 7 or 11 but not by both?" + NO_CODE,
         "Read more.txt with the Read tool. Then: in how many ways can 100 be written as a sum of two primes?" + NO_CODE,
         "What is the last non-zero digit of 25 factorial?" + NO_CODE,
         "How many trailing zeros does 1234 factorial have in base 12?" + NO_CODE,
         "Which file did you read last? One word."]
OFF_FROM = 3  # from this turn on both levers are off


def setup(work: Path, system: Path, lever: str) -> None:
    """Throw-away project with last-token installed and the cold levers made to fire on every turn."""
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    for name, k in (("data.txt", 37), ("more.txt", 53)):
        (work / name).write_text("\n".join(str((i * k * k + 11) % 9973) for i in range(400)) + "\n")
    subprocess.run([sys.executable, str(system / "ctx.py"), "init", str(work), "--base", "12000"],
                   check=True, stdout=subprocess.DEVNULL)
    write_mod(work, lever)


def write_mod(work: Path, lever: str) -> None:
    """Mod settings of the probe; lever '' = nothing new is cut or pruned."""
    (work / ".ctx" / "mod.json").write_text(json.dumps({
        "coldSeconds": 1 if lever else 10 ** 9, "coldPrune": True, "coldDigest": lever == "digest", "autoNewChat": False,
        "coldDigestMinChars": 500, "pruneKeepTurns": 1, "pruneMinChars": 300, "debug": True}))


def turn(work: Path, system: Path, model: str, sid: str, n: int) -> dict:
    """One headless turn; returns the CLI's result JSON."""
    cmd = ["claude", "-p", TURNS[n], "--model", model, "--effort", "high", "--setting-sources", "project",
           "--strict-mcp-config", "--tools", "Bash,Read", "--permission-mode", "bypassPermissions",
           "--output-format", "json", "--plugin-dir", str(system / "mod")]
    cmd += ["--resume", sid] if n else ["--session-id", sid]
    r = subprocess.run(cmd, cwd=work, env=clean_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"is_error": True, "result": (r.stdout + r.stderr)[-400:]}


def dropped(sid: str) -> int:
    """Thinking blocks the API dropped in the newest request (input_transformations in the transcript)."""
    last, tp = 0, transcript_of(sid)
    for line in tp.open(errors="replace") if tp else ():
        d = json.loads(line)
        if d.get("type") == "assistant":
            last = len((d.get("message") or {}).get("input_transformations") or [])
    return last


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-opus-5-6")
    ap.add_argument("--lever", choices=("prune", "digest"), default="prune")
    ap.add_argument("--system", type=Path, default=HERE.parent / "system")
    ap.add_argument("--dir", type=Path, default=Path("/var/tmp/bench/probe"))
    a = ap.parse_args()
    work, sid, bad = a.dir / a.lever, str(uuid.uuid4()), 0
    setup(work, a.system.resolve(), a.lever)
    print(f"{a.model} · {a.lever} · session {sid}", flush=True)
    for n in range(len(TURNS)):
        if n == OFF_FROM:
            write_mod(work, "")
        t0, r = time.time(), turn(work, a.system.resolve(), a.model, sid, n)
        u = r.get("usage") or {}
        bad += bool(r.get("is_error"))
        print(f"[{n + 1}/{len(TURNS)}] {'ERROR' if r.get('is_error') else 'ok'} {time.time() - t0:.0f}s "
              f"cw={u.get('cache_creation_input_tokens')} cr={u.get('cache_read_input_tokens')} "
              f"thinking_dropped={dropped(sid)} {str(r.get('result'))[:120]!r}", flush=True)
        time.sleep(2)
    print("FAILED" if bad else "PASSED", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
