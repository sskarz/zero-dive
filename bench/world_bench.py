"""Is the world model quicker? The same Calculator tasks with a real model: without it, and with an empty one that learns. Windows and macOS.

python bench/world_bench.py [provider:model] [--runs 3]
It uses the real mouse and keyboard. Calculator's own display is the judge, not the model. Nothing is written to world.json.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive.agent import Agent  # noqa: E402
from zerodive.eyes import Eyes  # noqa: E402
from zerodive.hands import Hands  # noqa: E402
from zerodive.models import Model, load_env  # noqa: E402
from zerodive.system import desktop  # noqa: E402
from zerodive.world import World  # noqa: E402

# The first can become a routine. The second hardly: its answer is a result, and one that was read is never said from memory.
TASKS = [("Open Calculator and enter 456", "456"), ("Open Calculator and press 7 times 8 equals", "56")]


def calculators() -> list:
    return [w for w in desktop.windows() if "calculator" in f"{w.title} {w.exe}".lower()]


def close() -> None:
    for w in calculators():
        desktop.ask_close(w.hwnd)
    end = time.perf_counter() + 3
    while calculators() and time.perf_counter() < end:
        time.sleep(0.1)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("model", nargs="?", default="")
    p.add_argument("--runs", type=int, default=3)
    args = p.parse_args()
    load_env()
    if calculators():
        print("Close Calculator first.")
        return 1
    model = Model(args.model)
    print(f"model: {model.spec}")
    model.warm()
    eyes, rows = Eyes(), []
    try:
        for way in ("without", "with"):
            world = World(on=way == "with")
            for run in range(1, args.runs + 1):
                for task, wanted in TASKS:
                    agent = Agent(model, eyes, Hands(), confirm=lambda q: False, ask=lambda q: "Decide yourself", show=lambda s: None, world=world)
                    out = agent.run(task)
                    first_word = model.timing.first if out.calls else 0
                    time.sleep(0.3)
                    shown = [f"{c.name} {c.value}" for c in eyes.scene(2).controls if c.role != "button"]
                    good = out.status == "done" and any(wanted in s for s in shown)
                    rows.append((way, run, good, out.seconds, out.calls))
                    print(f"{'pass' if good else 'FAIL'} {way:8} run {run}  {out.seconds:5.1f} s  first action {out.first_action:4.1f} s  {out.calls} calls  first word {first_word:4.0f} ms  {task}", flush=True)
                    if not good:
                        print("     ", out.status, ascii(out.answer)[:200], "\n     ", "\n      ".join(ascii(h)[:160] for h in out.history[-6:]))
                    close()
    finally:
        eyes.close()
    for way in ("without", "with"):
        for run in range(1, args.runs + 1):
            mine = [r for r in rows if r[:2] == (way, run)]
            if mine:
                print(f"{way:8} run {run}: median {statistics.median(r[3] for r in mine):.1f} s, {sum(r[4] for r in mine)} calls, {sum(r[2] for r in mine)}/{len(mine)} right")
    return 0 if rows and all(r[2] for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
