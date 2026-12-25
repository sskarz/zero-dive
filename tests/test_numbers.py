"""Several clicks in one line. The model picks the things and their order; the runner only remembers the places."""
import pytest

from test_goal import control
from zerodive.eyes import Scene
from zerodive.runner import Miss, Runner
from zerodive.script import BadLine, Target, parse


def test_the_lines():
    a = parse("click #7 #4, #9")
    assert a.target == Target(id=7) and a.more == (Target(id=4), Target(id=9))
    assert not parse("click #7").more and not parse('click "Save"').more


def test_the_model_has_to_read_the_numbers_itself():
    with pytest.raises(BadLine):
        parse("click numbers")


def test_every_place_is_found_before_the_first_click(monkeypatch):
    r, clicked = object.__new__(Runner), []
    monkeypatch.setattr(r, "_ready", lambda: None, raising=False)

    def find(target):
        if target.id == 9:
            raise Miss("#9 is no longer on screen")
        return control(target.id, "text", "1"), Scene(None)
    r.find, r.hands = find, type("Hands", (), {"click": lambda self, x, y: clicked.append((x, y))})()
    with pytest.raises(Miss):
        r.do_click(parse("click #7 #9"))
    assert not clicked


MAC_KEYS = ["Delete", "All Clear", "Percent", "Divide", "7", "8", "9", "Multiply", "Subtract", "Add", "Change Sign", "Point", "Equals"]
WINDOWS_KEYS = ["Clear", "Percent", "Divide by", "Seven", "Eight", "Multiply by", "Minus", "Plus", "Positive negative", "Equals"]


def matches(name, *controls, role=""):
    r = object.__new__(Runner)
    r.seen = None
    return [(c.role, c.name) for c in r._match_name(Scene(None, list(controls)), Target(name=name, role=role))]


def keys(names):
    return [control(i, "button", name, (i * 50, 100, i * 50 + 40, 140)) for i, name in enumerate(names, 1)]


@pytest.mark.parametrize("sign, mac, windows", [
    ("×", "Multiply", "Multiply by"), ("*", "Multiply", "Multiply by"), ("x", "Multiply", "Multiply by"), ("÷", "Divide", "Divide by"), ("/", "Divide", "Divide by"),
    ("+", "Add", "Plus"), ("-", "Subtract", "Minus"), ("−", "Subtract", "Minus"), ("=", "Equals", "Equals"), ("%", "Percent", "Percent"), ("±", "Change Sign", "Positive negative")])
def test_the_signs_on_the_keys_of_a_calculator(sign, mac, windows):
    """Real models click "×", but the system calls that key Multiply: each miss cost 2 s."""
    display = control(90, "text", "7 × 8 ÷ 2 + 1 - 3 = 5", (0, 0, 400, 40))
    for role in ("", "button"):
        assert matches(sign, display, *keys(MAC_KEYS), role=role) == [("button", mac)]
        assert matches(sign, display, *keys(WINDOWS_KEYS), role=role) == [("button", windows)]


def test_a_sign_is_only_a_key_where_there_is_a_calculator():
    assert matches("+", *keys(["Add", "Delete", "Equals"])) == []            # "Add" of a shop or a list
    assert matches("×", *keys(["Multiply", "Screen", "Overlay"])) == []      # how layers are mixed in a picture program
    assert matches("×", *keys([*MAC_KEYS, "×"])) == [("button", "×")]        # what is really called that comes first


def test_other_names_in_a_calculator_are_found_as_before():
    assert matches("7", *keys(MAC_KEYS)) == [("button", "7")]
    assert matches("Multiply", *keys(MAC_KEYS)) == [("button", "Multiply")]
    assert matches("⌫", *keys(MAC_KEYS)) == [] and matches("", *keys(MAC_KEYS)) == []
