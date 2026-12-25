"""What ZeroDive has learned about the programs on this computer: a symbolic world model.

A place is a program, or a website in the browser. In each place it notes what an action did, in the words of the system:
"in Notepad, ctrl+s brings the field File name and the button Save". Nothing is guessed from pictures, and no model is asked for it.
It is used in two ways, and both save calls to the AI model, which is where nearly all of the time goes:

1. Hints. The model is told what its next actions will bring, so it can write a plan past what is on the screen now.
2. Routines. A request that one plan has already done, with proof, is done again without the model. Before each step the control
   must be as it was then (same place, name and state), every step is checked as always, and so is the end. When anything differs,
   the model takes over from there.

It never replaces a check: what happened before is no proof of what happens now. Steps that ask for permission are never in a routine.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .eyes import Control, Scene
from .script import Action

FILE = Path(__file__).resolve().parents[1] / "world.json"       # stays on this computer, next to logs/
VERSION = 1

_SIGNS = ("button", "menuitem", "tab", "edit", "checkbox", "radio", "combobox", "spinner", "slider")      # what a program is made of, not what is in it
_FRAME = re.compile(r"^(?:(?:minimi[sz]e|maximi[sz]e|restore|close|zoom|(?:enter |exit )?full ?screen)(?: button)?|system|help|context help)$", re.I)
_PRIVATE = re.compile(r"@|\d{3}|https?:|[\\/]\w+[\\/]")          # an address, a number, a path: somebody's, not the program's
_HOST = re.compile(r"^https?://(?:www\.)?([^/:?#]+)", re.I)
_KEYS = re.compile(r"^(?:.+\+.+|f\d{1,2})$", re.I)               # shortcuts. What a plain key such as Enter does depends on too much
_POINTS_BACK = re.compile(r"\b(?:it|its|that|this|these|those|them|they|he|she|him|her|there|here|again|same|one|ones|other|another|next|previous|last|latest|"
                          r"first|more|else|instead|back|also|too|rest|now|today|tomorrow|tonight|yesterday|current|still)\b", re.I)
_REPEATS = {"open", "focus", "minimize", "maximize", "close", "click", "doubleclick", "type", "press", "scroll", "wait", "expect"}
ACTS = _REPEATS - {"wait", "expect"}
ANYWHERE = "*"
_MEETS = {"open", "click", "doubleclick", "rightclick", "type", "press"}      # the runner tells for these what they act on


def quoted(words: str) -> str:
    return json.dumps(words, ensure_ascii=False)


def place(scene: Scene | None) -> str:
    """The program, and for a web page its site. Not the title: that is the user's document, mail or chat."""
    if not scene or not scene.window:
        return ""
    exe = scene.window.exe.lower()
    for c in scene.controls:
        if c.role == "document" and (m := _HOST.match(c.value or "")):
            return f"{exe}|web:{m[1].lower()}"
    kind = re.sub(r"[\[{(;].*|[0-9a-f-]{8,}|\d+", "", scene.window.cls)
    return f"{exe}|{kind}" + (f"|{scene.window.title[:40]}" if scene.window.cls == "#32770" else "")      # a dialog of Windows, such as "Save As"


def sign(c: Control, web: bool = False) -> str:
    """How a control is called, or nothing when the name may be somebody's words rather than the program's."""
    name = re.sub(r"\s+", " ", c.name).strip()
    if c.role not in _SIGNS or not 0 < len(name) <= 40 or _FRAME.match(name) or _PRIVATE.search(name) or web and c.role == "tab":
        return ""                        # the tabs of a browser are called like the pages that are open
    return f"{c.role} {quoted(name)}"


def signs(scene: Scene) -> list[str]:
    web = "|web:" in place(scene)
    return list(dict.fromkeys(s for s in (sign(c, web) for c in scene.controls) if s))


def shape(c: Control | None) -> list | None:
    """What must be the same before a step is done again: a switch that is already on must not be clicked a second time."""
    return [c.role, re.sub(r"\s+", " ", c.name).strip(), c.state, bool(c.value)] if c else None


def label(where: str) -> str:
    exe, _, rest = where.partition("|")
    kind, _, title = rest.partition("|")
    return title or (kind[4:] if kind.startswith("web:") else exe.removesuffix(".exe"))


class Changed(Exception):
    """A step of a routine finds something else than last time."""


class World:
    MOST_EFFECTS, MOST_ROUTINES = 2000, 200
    NAMES = 14                           # new controls kept of one action
    ROOM = 1400                          # letters of hints in one request

    def __init__(self, path: Path | None = None, on: bool = True):
        """Without a path it is only in memory."""
        self.path, self.on = path, on
        self.effects: dict[str, dict[str, dict]] = {}    # place -> action -> what it did
        self.routines: dict[str, dict] = {}              # request -> steps
        self.dirty = False
        self.last = ""                                   # the request whose routine was last kept or used
        self.start()

    # --- on disk --------------------------------------------------------------------------
    @classmethod
    def load(cls, path: Path = FILE, on: bool = True) -> World:
        world = cls(path if on else None, on)
        if on:
            try:
                data = json.loads(path.read_text("utf-8"))
                if data["version"] == VERSION and isinstance(data["effects"], dict) and isinstance(data["routines"], dict):
                    world.effects, world.routines = data["effects"], data["routines"]
            except (OSError, ValueError, KeyError, TypeError):
                pass                     # nothing yet, or damaged: start over
        return world

    def save(self) -> None:
        if not (self.path and self.dirty):
            return
        count = sum(map(len, self.effects.values()))
        if count > self.MOST_EFFECTS:
            old = sorted((e["when"], p, a) for p, known in self.effects.items() for a, e in known.items())[:count - self.MOST_EFFECTS * 9 // 10]
            for _, p, a in old:
                del self.effects[p][a]
            self.effects = {p: known for p, known in self.effects.items() if known}
        for name in sorted(self.routines, key=lambda k: self.routines[k]["when"])[:-self.MOST_ROUTINES]:
            del self.routines[name]
        new = self.path.with_suffix(".part")
        try:
            new.write_text(json.dumps({"version": VERSION, "effects": self.effects, "routines": self.routines}, ensure_ascii=False, indent=1), "utf-8")
            os.replace(new, self.path)
            self.dirty = False
        except OSError:
            pass                         # it only costs a little time

    def forget(self) -> None:
        self.effects, self.routines, self.last = {}, {}, ""
        if self.path:
            self.path.unlink(missing_ok=True)

    # --- learning -------------------------------------------------------------------------
    def start(self) -> None:
        """A new request."""
        self.pending: dict | None = None                 # the last action, whose effect is still showing
        self.trace: list[dict] | None = []               # the steps of this request; None when they cannot be done again
        self.step: dict | None = None
        self.met = False                                 # did this step get as far as acting?
        self.wanted: dict | None = None                  # the step of a routine that is being done
        self.home = ""                                   # where the request began

    def begin(self, action: Action) -> None:
        """The runner takes up this action."""
        self.step, self.met = {"raw": action.raw, "at": None}, False
        if action.verb not in _MEETS and action.verb not in ("expect", "wait"):
            self._close()                # what is seen from now on may be the work of this one
        if action.verb not in _REPEATS or action.more or any(t and (t.point or t.role in ("seen", "dot", "place", "by")) for t in (action.target, action.target2)):
            self.trace = None

    def meets(self, action: Action, scene: Scene | None, control: Control | None, alone: bool = True) -> None:
        """Just before it acts: what it acts on, and in which place. `alone`: no other control has this kind and name."""
        if not self.on:
            return
        where = place(scene) if scene else ANYWHERE
        at = [where, shape(control)]
        if self.wanted and self.wanted["at"] and self.wanted["at"] != at:
            raise Changed("the screen is not as it was the last time")
        self._close()
        self.met = True
        if self.step:
            self.step["at"] = at
            if action.target and action.target.id is not None:       # a number is only good for one list
                name = re.sub(r"\s+", " ", control.name).strip() if control else ""
                if alone and name:
                    rest = f" {quoted(action.text)}" if action.verb == "type" else ""
                    self.step["raw"] = f"{action.verb} {control.role} {quoted(name)}{rest}"
                else:
                    self.trace = None
            if control and control.value == "(password)":
                self.trace = None
        what = self._name(action, control, where)
        readable = not scene or scene.readable
        if what and where and readable:
            self.pending = {"at": where, "what": what, "before": set(signs(scene)) if scene else set(), "after": None, "to": "", "good": None}

    @staticmethod
    def _name(action: Action, control: Control | None, where: str) -> str:
        """The action as a symbol. Empty for one whose effect depends on more than the place."""
        if action.verb in ("click", "doubleclick", "rightclick") and control:
            called = sign(control, "|web:" in where)
            return f"{action.verb} {called}" if called else ""
        if action.verb == "press" and action.amount <= 1 and _KEYS.match(action.text):
            return f"press {action.text.lower()}"
        if action.verb == "open" and not re.search(r"[./\\:]", action.text) and not _PRIVATE.search(action.text):
            return f"open {quoted(action.text.strip().lower())}"
        return ""

    def see(self, scene: Scene | None) -> None:
        """Any look at the window in front. The last one before the next action shows what the action has done."""
        if self.pending and scene and scene.window and scene.readable:
            self.pending["after"], self.pending["to"] = signs(scene), place(scene)

    def end(self, status: str, taken: bool = False) -> None:
        """How the action went. When the user took the mouse, its effect says nothing."""
        if taken or status == "denied":
            self.pending, self.trace = None, None
        elif self.pending and self.met:      # else it never came to acting, and this is still about the one before
            self.pending["good"] = status in ("ok", "weak")
        if self.trace is not None and self.step:
            if status in ("ok", "weak"):
                self.trace.append({**self.step, "status": status})
            else:
                self.trace = None
        self.step = None

    def drop(self) -> None:
        """Something came up by itself, so what is on the screen now is not the work of the last action."""
        self.pending, self.trace = None, None

    def asked(self) -> None:
        """A step needs the user's permission. It is thought about every time."""
        self.trace = None

    def _close(self) -> None:
        """The next action begins, or the request is over: what did the last one do?"""
        did, self.pending = self.pending, None
        if not did or did["good"] is None:
            return
        known = self.effects.setdefault(did["at"], {})
        old = known.get(did["what"])
        if not did["good"]:
            if old:
                old["fails"] += 1
                self.dirty = True
            return
        if did["after"] is None:
            return
        new = [s for s in did["after"] if s not in did["before"]][:self.NAMES]
        if not new and did["to"] == did["at"]:
            return                       # nothing that has a name
        # Another outcome than before: the newest counts, because programs change.
        same = bool(old) and old["to"] == did["to"] and len(set(old["new"]) ^ set(new)) <= max(2, len(new) // 3)
        known[did["what"]] = {"to": did["to"], "new": new, "times": old["times"] + 1 if same else 1, "fails": 0, "when": round(time.time())}
        self.dirty = True

    def finish(self) -> None:
        """The request is over."""
        self._close()
        self.wanted = None
        self.save()

    # --- hints ----------------------------------------------------------------------------
    def hints(self, task: str, scene: Scene) -> str:
        """What the actions that are possible now did before, and what could be done after them. Those that fit the request come first."""
        if not self.on or not scene.window:
            return ""
        words = {w for w in re.findall(r"\w{3,}", task.lower())} - {"the", "and", "for", "with", "that", "this", "please", "then"}
        here, shown = place(scene), {s for s in signs(scene)}

        def fits(what: str, e: dict) -> int:
            said = lambda text: sum(w in text.lower() for w in words)
            return 3 * said(what) + said(" ".join(e["new"]))

        def possible(where: str, visible: set[str] | None) -> list[tuple[str, dict]]:
            """Buttons that are not there now are left out."""
            found = [(a, e) for a, e in self.effects.get(where, {}).items() if e["fails"] < 2
                     and (a.startswith("press ") or visible is None or a.partition(" ")[2] in visible)]
            return sorted(found, key=lambda x: (-fits(*x), -x[1]["times"], -x[1]["when"]))

        opens = [(a, e) for a, e in self.effects.get(ANYWHERE, {}).items() if e["fails"] < 2 and json.loads(a[5:]) in task.lower()]
        first = opens[:2] + possible(here, shown)[:8]
        rows, done = [], set()

        def row(where: str, what: str, e: dict) -> None:
            if (where, what) in done:
                return
            done.add((where, what))
            to = f"{label(e['to'])}: " if e["to"] != where else ""
            rows.append(f"- {'' if where in (here, ANYWHERE) else f'in {label(where)}, '}{what} -> {to}{', '.join(e['new']) or 'that window'}")
        for what, e in first:
            row(here if not what.startswith("open ") else ANYWHERE, what, e)
        for what, e in first:            # one step further: what the new controls did
            after = e["to"] or here
            for a, n in possible(after, set(e["new"]) if after == here else None)[:4]:
                row(after, a, n)
        out, room = [], self.ROOM
        for r in rows:
            room -= len(r) + 1
            if room < 0:
                break
            out.append(r)
        return "\n".join(out)

    # --- routines -------------------------------------------------------------------------
    @staticmethod
    def request(task: str) -> str:
        """The request without case and signs. Empty when its words mean something else each time, such as "close it" or "the next one"."""
        words = " ".join(re.findall(r"[\w'+*/=%.-]*\w|[+*/=%-]", task.lower().replace("\u2019", "'")))
        return "" if not words or len(words) > 300 or _POINTS_BACK.search(words) else words

    def keep(self, request: str, answer: str) -> None:
        """This request was done with one plan, and the end was proven."""
        if not (self.on and request and self.trace):
            return
        steps = self.trace
        if not any(s["raw"].split(" ")[0].lower() in ACTS for s in steps) or any(re.search(r"#\d", re.sub(r'"(?:[^"\\]|\\.)*"', "", s["raw"])) for s in steps):
            return                       # an expect with a number in it
        if set(re.findall(r"\d+", answer)) - set(re.findall(r"\d+", request)):
            return                       # the answer was read somewhere, and may be another the next time
        home = ANYWHERE if steps[0]["raw"].lower().startswith("open ") else self.home
        if home:
            self.routines[request] = {"home": home, "steps": steps, "answer": answer, "times": 0, "when": round(time.time())}
            self.last, self.dirty = request, True

    def routine(self, request: str, scene: Scene) -> dict | None:
        found = self.routines.get(request) if self.on and request else None
        return found if found and found["home"] in (ANYWHERE, place(scene)) else None

    def worked(self, request: str) -> None:
        if found := self.routines.get(request):
            found["times"] += 1
            found["when"] = round(time.time())
            self.last, self.dirty = request, True

    def unlearn(self, request: str = "") -> None:
        """It did not work out, or the user says that it was wrong."""
        if self.routines.pop(request or self.last, None):
            self.dirty = True

    # --- for people -----------------------------------------------------------------------
    def report(self) -> str:
        rows = [f"{sum(map(len, self.effects.values()))} effects in {len(self.effects)} places, {len(self.routines)} routines"]
        for where, known in sorted(self.effects.items()):
            rows.append(f"\n{'opening an app' if where == ANYWHERE else label(where)}")
            rows += [f"  {a} -> {label(e['to'])}: {', '.join(e['new'][:6])}{' ...' if len(e['new']) > 6 else ''}  ({e['times']}x)" for a, e in known.items()]
        if self.routines:
            rows.append("\nRoutines")
            rows += [f"  {name}  ({r['times']}x without the model)\n" + "\n".join(f"      {s['raw']}" for s in r["steps"]) for name, r in self.routines.items()]
        return "\n".join(rows)
