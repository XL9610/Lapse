"""Rules about `spec/`, the owner recipes and the factory's agent files that were prose for agents.

Spec 00 §6: item ids are unique, every id that is named exists, every [自动] acceptance item is
named by the test that covers it, and every [人工] item has a recipe in `tools/review.py`.
"""

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = sorted((ROOT / "spec").glob("*.md"))
AGENTS = ROOT / ".claude" / "agents"
ID = r"[A-Z][A-Z0-9]{1,3}-(?:R|AC)\d+[a-z]?"
ITEM = re.compile(rf"^- \*\*({ID})\b(.*)", re.M)

# an id given to two items; LC-AC10 was one until the [人工] one became LC-AC42 (2026-12-24)
SHARED_IDS: set[str] = set()
# checked by CI or the installer build itself, or by operating the app: there is nothing to
# register or to name
CI_ITEMS = {"OV-AC1", "OV-AC2", "OV-AC3", "INS-AC4"}
OPERATED_BY_HAND = {
    *("WF-AC3", "WF-AC4", "LC-AC22", "UI-AC3", "UI-AC4", "UI-AC30", "FT-AC1"),
    *("LC-AC28", "LC-AC40", "LC-AC41"),  # runs of three sets, comparison films, operating the app
    *("INS-AC5", "INS-AC6", "INS-AC10"),
}
# Agent text is loaded on every job. An ablation on 2026-12-24 (two real tasks, three runs each)
# decided what stays; a rule that a script can check belongs in a script.
AGENT_TEXT_LIMIT = 15_000


def items():
    for path in SPEC:
        for match in ITEM.finditer(path.read_text(encoding="utf-8")):
            yield path, match.group(1), match.group(2)


def text_of(*folders):
    return "\n".join(
        path.read_text(encoding="utf-8")
        for folder in folders
        for path in sorted((ROOT / folder).rglob("*"))
        if path.suffix in {".py", ".md", ".js"} and "vendor" not in path.parts
    )


def test_each_spec_id_is_given_once():
    count = Counter(item for _, item, _ in items())
    assert {item for item, n in count.items() if n > 1} == SHARED_IDS


def test_every_spec_id_named_anywhere_exists():
    known = {item for _, item, _ in items()}
    known |= set(re.findall(rf"^\| \*\*({ID})\*\*", text_of("spec"), re.M))  # spec 90 is a table
    named = set(re.findall(rf"\b{ID}\b", text_of("spec", "lapse", "tests", "tools", ".claude")))
    # `UI-R1` followed by a letter of the sentence is not an id with a suffix
    assert {item for item in named - known if item.rstrip("abcdefgh") not in known} == set()


def test_every_automatic_acceptance_item_is_named_by_a_test():
    """Without the id nobody can tell a covered item from a forgotten one."""
    tests = text_of("tests")
    missing = [
        item
        for _, item, rest in items()
        if rest.lstrip("* ").startswith("[自动]")
        and item not in CI_ITEMS
        and not re.search(rf"{item}(?!\d)", tests)
        and not re.search(rf"_{item.replace('-', '_').lower()}(?!\d)", tests)
    ]
    assert missing == []


def test_every_owner_item_has_a_recipe():
    review = (ROOT / "tools" / "review.py").read_text(encoding="utf-8")
    recipes = set(re.findall(r'RECIPES\["([^"]+)"\]', review))
    owner = {item for _, item, rest in items() if rest.lstrip("* ").startswith("[人工]")}
    assert owner - recipes == OPERATED_BY_HAND


def test_the_agent_files_are_the_ones_the_factory_uses():
    """A reviewer that no route names is text nobody reads."""
    config = json.loads((ROOT / "factory" / "config.json").read_text(encoding="utf-8"))
    routes = [*config["routing"].values(), *config["surface_reviewers"].values()]
    routed = {f"reviewer-{name}" for route in routes for name in route}
    steps = {"intake", "spec-writer", "builder", "approver"}
    assert {path.stem for path in AGENTS.glob("*.md")} == routed | steps


def test_agent_text_stays_short():
    files = [*AGENTS.glob("*.md"), *(ROOT / ".claude" / "skills").rglob("*.md")]
    size = sum(len(path.read_bytes().replace(b"\r\n", b"\n")) for path in files)
    assert size <= AGENT_TEXT_LIMIT, f"{size} bytes: turn the rule into a check instead"
