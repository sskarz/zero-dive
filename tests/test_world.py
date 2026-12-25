"""The world model, with the real runner and agent on a pretend desktop: a small editor with a menu and a Save As dialog."""
import json
import re
from types import SimpleNamespace

import numpy as np
import pytest

from test_goal import FakeModel
from zerodive import agent as agent_module
from zerodive import runner as runner_module
from zerodive.agent import Agent
from zerodive.eyes import Control, Scene
from zerodive.window import Window
from zerodive.world import World, place, sign


def window(hwnd, title, exe, cls):
    values = {"hwnd": hwnd, "title": title, "exe": exe, "cls": cls, "pid": 7, "rect": (0, 0, 900, 700)}
    return Window(**{f: values[f] for f in Window.__dataclass_fields__})


class Editor:
    """ctrl+shift+s opens Save As; its Save button writes the file. Dark is a switch."""

    def __init__(self):
        self.text, self.file, self.name, self.dark, self.focus, self.saved = "", "", "Untitled", False, "Page", []
        self.dialog = self.running = self.rename = False
        self.sent, self.waited, self.clicks = 0, 0.0, []
        self.meddled = False

    @property
    def rows(self):
        if not self.running:
            return [("button", "Start", "", "")] + [("button", f"Icon {x}", "", "") for x in "abcdefgh"]
        if self.dialog:
            return [("edit", "File name", self.file, ""), ("button", "Store" if self.rename else "Save", "", ""), ("button", "Cancel", "", "")]
        return [("edit", "Page", self.text, ""), ("checkbox", "Dark", "", "on" if self.dark else "off"), ("button", "Bold", "", ""), ("text", f"File: {self.name}", "", "")] + \
            [("button", f"Tool {x}", "", "") for x in "abcdefgh"]

    @property
    def window(self):
        if not self.running:
            return window(1, "Desk", "desk.exe", "Desk")
        return window(3, "Save As", "editor.exe", "#32770") if self.dialog else window(2, f"{self.name} - Editor", "editor.exe", "Editor")

    def scene(self, *a, hwnd=0, **k):
        return Scene(self.window, [Control(**{f: v for f, v in dict(id=n, role=r, name=name, rect=(10, 40 * n, 200, 40 * n + 30), value=value, state=state, enabled=True,
                                   focused=name == self.focus, auto_id="", key=(self.window.hwnd, n), hwnd=self.window.hwnd).items() if f in Control.__dataclass_fields__})
                                   for n, (r, name, value, state) in enumerate(self.rows, 1)])

    # the hands
    def click(self, x, y, button="left", count=1):
        name = self.rows[y // 40 - 1][1]
        self.clicks.append(name)
        if name in ("Page", "File name"):
            self.focus = name
        elif name == "Dark":
            self.dark = not self.dark
        elif name in ("Save", "Store"):
            self.name, self.dialog, self.focus = self.file, False, "Page"
            self.saved.append(self.file)
        elif name == "Cancel":
            self.dialog, self.focus = False, "Page"
        self.sent += 1

    def press(self, combo):
        if combo == "ctrl+shift+s":
            self.dialog, self.file, self.focus = True, "", "File name"
        elif combo in ("ctrl+a", "cmd+a"):          # what is typed now replaces it
            self.file = "" if self.focus == "File name" else self.file
            self.text = "" if self.focus == "Page" else self.text

    def insert(self, words):
        if self.focus == "Page":
            self.text += words
        else:
            self.file += words
        return True


@pytest.fixture
def pc(monkeypatch):
    pc = Editor()
    find = lambda h: pc.window if h == pc.window.hwnd else None
    fakes = {"windows": lambda *a, **k: [pc.window], "foreground": lambda: pc.window.hwnd, "pid_of": lambda h: 7, "title": lambda h: pc.window.title,
             "class_name": lambda h: pc.window.cls, "shown": lambda h: h in (pc.window.hwnd, 2), "exists": lambda h: True, "describe": find, "OWN_PIDS": set(),
             "root_at": lambda x, y: pc.window.hwnd, "exe_of": lambda p: pc.window.exe, "blocks_input": lambda h: False, "activate": lambda h, s=1: True,
             "minimized": lambda h: False, "frame_rect": lambda h: (0, 0, 900, 700), "is_settings_page": lambda s: False, "is_path": lambda s: False,
             "running_games": lambda: [], "self_elevated": lambda: False, "open_app": lambda i: setattr(pc, "running", True), "installed_apps": lambda: {"Editor": "editor"},
             "desktop_shortcuts": lambda: {}, "cursor": lambda: (0, 0)}
    for name, value in fakes.items():
        monkeypatch.setattr(runner_module.desktop, name, value)
    monkeypatch.setattr(Agent, "_logs", staticmethod(lambda: False))
    look = lambda rect: np.full((30, 30, 3), hash((pc.text, pc.file, pc.name, pc.dark, pc.dialog, pc.focus)) % 200, np.int16)
    pc.eyes = SimpleNamespace(scene=pc.scene, screen=SimpleNamespace(thumb=look, crop=lambda r: (look(r).astype(np.uint8), r), jpeg=lambda *a: ("", (1, 1), (0, 0, 1, 1))))
    nothing = lambda *a, **k: None
    pc.hands = SimpleNamespace(sleep=nothing, check=nothing, arm=nothing, disarm=nothing, give_way=nothing, regain=nothing, move=nothing, glide=nothing, waited=0.0, sent=0,
                               meddled=False, click=pc.click, press=pc.press, insert=pc.insert, type=pc.insert, type_keys=pc.insert)
    return pc


class Planner(FakeModel):
    """Writes only names that it has been shown, as a careful model does: on the list, or in the hints."""
    vision = False

    def __init__(self):
        super().__init__()

    def stream(self, system, text, image="", max_tokens=1200, tries=4, earlier=(), think=True):
        self.asked.append((text, bool(image), []))
        yield self.plan(text)

    def plan(self, text):
        name = re.search(r'as heard: "save as (\w+)', text, re.I)
        screen, wanted = text.rpartition("Screen now")[2], name[1] if name else "x"
        store = 'type edit "File name" "%s"\nclick button "%s"\nexpect "File: %s"\ndone "Saved."\n'
        for button in ("Save", "Store"):
            if f'button "{button}"' in screen:
                return store % (wanted, button, wanted)
        if 'edit "File name"' in text and 'button "Save"' in text:
            return "press ctrl+shift+s\n" + store % (wanted, "Save", wanted)
        return "press ctrl+shift+s\nlook\n"


def agent(pc, world, model=None):
    return Agent(model or Planner(), pc.eyes, pc.hands, ask=lambda q: pytest.fail(q), show=lambda s: None, world=world)


def test_two_calls_then_one_then_none(pc):
    pc.running, world = True, World()
    calls = []
    for name in ("plan", "notes", "notes"):
        a = agent(pc, world)                 # each time a new chat
        out = a.run(f"Save as {name}")
        assert (out.status, out.answer) == ("done", "Saved.")
        calls.append(out.calls)
    assert calls == [2, 1, 0] and pc.saved == ["plan", "notes", "notes"]


def test_without_it_every_time_costs_the_same(pc):
    pc.running, world = True, World(on=False)
    assert [agent(pc, world).run("Save as plan").calls for _ in range(3)] == [2, 2, 2]
    assert not world.effects and not world.routines


def test_the_model_takes_over_when_a_button_has_changed(pc):
    pc.running, world = True, World()
    for _ in range(2):
        agent(pc, world).run("Save as plan")
    assert "save as plan" in world.routines
    pc.rename = True
    a = agent(pc, world)
    out = a.run("Save as plan")
    assert out.status == "done" and out.calls == 1 and pc.saved[-1] == "plan"
    assert "done from memory" in a.model.asked[0][0] and "no" in a.model.asked[0][0]
    assert "save as plan" not in world.routines             # it has to be proven anew


def fixed(*replies):
    model = FakeModel(*replies)
    model.vision = False
    return model


def test_a_switch_that_is_on_already_is_not_clicked_again(pc):
    pc.running, world = True, World()
    plan = 'click "Dark"\nexpect "Dark" = "on"\ndone "Dark mode is on."\n'
    assert agent(pc, world, fixed(plan)).run("turn on dark mode").calls == 1
    assert pc.dark and "turn on dark mode" in world.routines
    a = agent(pc, world, fixed('done "It is on already."\n'))
    out = a.run("turn on dark mode")
    assert pc.dark and pc.clicks == ["Dark"] and out.answer == "It is on already."
    pc.dark = False                                        # as it was the first time
    world.routines.clear()
    agent(pc, world, fixed(plan)).run("turn on dark mode")
    pc.dark = False
    assert agent(pc, world, fixed()).run("Please turn on dark mode.").calls == 0 and pc.dark


def test_an_app_is_opened_and_known_afterwards(pc):
    world = World()
    plan = 'open "Editor"\ntype "hello"\nexpect "hello"\ndone "Written."\n'
    out = agent(pc, world, fixed(plan)).run("open Editor and write hello")
    assert out.answer == "Written." and world.routines["open editor and write hello"]["home"] == "*"
    assert 'button "Bold"' in world.effects["*"]['open "editor"']["new"]
    assert 'open "editor" -> editor' in world.hints("open the editor and make it bold", pc.scene())
    pc.text = "my own words"                               # the page is not empty now, so nothing may be typed into it blindly
    a = agent(pc, world, fixed('ask "Into the same page?"\n'))
    a.ask = lambda q: a.hands.__dict__.update(check=lambda: (_ for _ in ()).throw(runner_module.Denied("x"))) or "no"
    a.run("open Editor and write hello")
    assert pc.text == "my own words"


def test_what_needs_permission_is_never_a_routine(pc):
    pc.running, world, asked = True, World(), []
    a = Agent(fixed('click "Delete"\nexpect gone "Bold"\ndone "Gone."\n', 'done "Gone."\n'), pc.eyes, pc.hands, confirm=lambda q: asked.append(q) or True, show=lambda s: None, world=world)
    real = Editor.rows.fget
    pc.__class__ = type("E", (Editor,), {"rows": property(lambda s: [("button", "Delete", "", "") if r[1] == "Bold" and "Delete" not in s.clicks else r
                                                                     for r in real(s) if not (r[1] == "Bold" and "Delete" in s.clicks)])})
    a.run("delete the bold button")
    assert asked and "Delete" in pc.clicks and not world.routines


@pytest.mark.parametrize("task", ["close it", "open the last one", "do that again", "What is 4 times 5?", "click the other button"])
def test_requests_that_mean_something_else_each_time(pc, task):
    pc.running, world = True, World()
    a = agent(pc, world, fixed('click "Bold"\n'))
    a._set_task(task) if not setattr(a, "exact", None) and not setattr(a, "during", "") else None
    assert a._repeatable() == ""


def test_numbers_and_signs_stay_apart():
    assert World.request("press 7 x 8") != World.request("press 7 x 9") and World.request("type 1+2") != World.request("type 1-2")


def test_an_answer_that_was_read_is_not_kept():
    world = World()
    world.trace, world.home = [{"raw": 'click "Total"', "at": None, "status": "ok"}], "x"
    world.keep("add everything up", "It comes to 441.")
    assert not world.routines
    world.keep("add everything up", "Done.")
    assert world.routines


def test_a_complaint_unlearns(pc):
    pc.running, world = True, World()
    a = agent(pc, world)
    a.run("Save as plan")
    a.new_chat()
    a.run("Save as plan")
    assert "save as plan" in world.routines
    a.model = fixed('done "Sorry."\n')
    a.run("No, that was wrong")
    assert not world.routines


def test_names_that_belong_to_somebody_are_not_kept():
    c = lambda role, name: Control(**{f: v for f, v in dict(id=1, role=role, name=name, rect=(0, 0, 9, 9), value="", state="", enabled=True, focused=False, auto_id="",
                                   key=(), hwnd=1).items() if f in Control.__dataclass_fields__})
    assert sign(c("button", "Save")) == 'button "Save"'
    for role, name in (("listitem", "Dr. Smith, test results"), ("button", "sam@example.com"), ("button", "Call 555 1234"), ("button", "Minimize"), ("link", "News"), ("button", "x" * 60)):
        assert sign(c(role, name)) == ""
    assert sign(c("tab", "My bank"), web=True) == ""


def test_places():
    page = Control(**{f: v for f, v in dict(id=1, role="document", name="Inbox (3) - sam", rect=(0, 0, 9, 9), value="https://www.example.com/u/sam?q=1", state="", enabled=True,
                      focused=False, auto_id="", key=(), hwnd=1).items() if f in Control.__dataclass_fields__})
    assert place(Scene(window(1, "Inbox (3) - sam", "brave.exe", "Chrome_WidgetWin_1"), [page])) == "brave.exe|web:example.com"
    assert "secret" not in place(Scene(window(1, "secret plan - Editor", "editor.exe", "Editor"), []))


def test_it_is_kept_on_disk_and_damage_is_survived(pc, tmp_path):
    pc.running, file = True, tmp_path / "world.json"
    for _ in range(2):
        agent(pc, World.load(file)).run("Save as plan")
    assert json.loads(file.read_text("utf-8"))["version"] == 1
    assert agent(pc, World.load(file)).run("Save as plan").calls == 0
    assert "press ctrl+shift+s" in World.load(file).report()
    file.write_text("{broken", "utf-8")
    assert World.load(file).effects == {}
    off = World.load(file, on=False)
    off.save()
    assert file.read_text("utf-8") == "{broken"
    World.load(file).forget()
    assert not file.exists()


def test_hints_stay_short():
    world, scene = World(), Scene(window(1, "x", "a.exe", "A"), [])
    world.effects["a.exe|A"] = {f"press ctrl+{n}": {"to": "a.exe|A", "new": [f'button "{"y" * 38}{i}"' for i in range(14)], "times": 1, "fails": 0, "when": n} for n in range(50)}
    assert 0 < len(world.hints("anything", scene)) <= World.ROOM
