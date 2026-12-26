"""Which projects need attention, from what is in their folders and lists. Every reason is evidence."""
from datetime import date

import pytest

from core import goals, planner
from core.knowledge import graph, project_intel, projects, recall


@pytest.fixture
def shop(tmp_path):
    folder = tmp_path / "code" / "shop"
    folder.mkdir(parents=True)
    (folder / "app.py").write_text("x = 1  # TODO: handle refunds\n", encoding="utf-8")
    (folder / "requirements.txt").write_text("flask==3\n", encoding="utf-8")
    (folder / ".env").write_text("KEY=supersecret TODO\n", encoding="utf-8")
    projects.add("shop", str(folder))
    return folder


def test_facts_come_from_the_folder_and_never_from_key_files(shop):
    facts = project_intel.facts(projects.find("shop"))
    assert facts["technologies"] == ["Python", "Flask"] and facts["todos"] == 1
    assert not facts["readme"] and not facts["tests"] and "supersecret" not in str(facts)


def test_the_review_puts_the_neediest_first_and_says_why(shop, tmp_path):
    fine = tmp_path / "code" / "blog"
    (fine / "tests").mkdir(parents=True)
    (fine / "README.md").write_text("# Blog", encoding="utf-8")
    (fine / "tests" / "test_a.py").write_text("def test_a(): pass\n", encoding="utf-8")
    projects.add("blog", str(fine))
    planner.add_task("fix shop checkout", due="2026-01-01")
    goals.add("launch", due="2026-02-01", project="shop")
    said = project_intel.review(today=date(2026, 3, 1))
    assert said.index("shop") < said.index("blog")
    for reason in ("1 overdue task", "goal “launch” is past its date", "no README", "no tests"):
        assert reason in said
    assert "blog [Python]: nothing stands out" in said


def test_a_missing_folder_is_reported(shop):
    for item in shop.iterdir():
        item.unlink()
    shop.rmdir()
    assert "folder is not there" in project_intel.review()


def test_discovery_looks_one_level_into_the_folder_named_and_adds_nothing(shop):
    new = shop.parent / "api"
    new.mkdir()
    (new / "go.mod").write_text("module api", encoding="utf-8")
    (shop.parent / "photos").mkdir()
    found = project_intel.discover(str(shop.parent))
    assert [(name, tech) for name, _path, tech in found] == [("api", ["Go"])], "the listed one and the plain folder are left out"
    assert len(projects.all_projects()) == 1
    with pytest.raises(projects.ProjectError):
        project_intel.discover("~")


def test_the_map_links_only_what_names_or_contains_each_other(shop):
    planner.add_task("fix shop checkout")
    planner.add_task("buy milk")
    goals.add("launch", project="shop")
    said = graph.related("shop")
    assert "uses technology Flask" in said and "fix shop checkout" in said and "launch" in said
    assert "milk" not in said and "named in the text" in said and "set by you" in said
    assert "shop" in graph.related("flask")
    assert "Nothing is linked" in graph.related("zebra")


def test_search_reaches_tasks_notes_and_goals(shop):
    planner.add_task("renew the domain")
    planner.add_note("the wifi is on the router")
    goals.add("learn kubernetes")
    for query, kind in (("domain", "task"), ("router", "note"), ("kubernetes", "goal")):
        assert kind in [hit.kind for hit in recall.search(query)]


def test_copies_of_the_same_document_are_found(tmp_path):
    from core.documents import library
    for name, text in (("a.txt", "same"), ("b.txt", "same"), ("c.txt", "other")):
        (tmp_path / name).write_text(text, encoding="utf-8")
        library.add(tmp_path / name)
    assert [sorted(group) for group in library.duplicates()] == [["a.txt", "b.txt"]]
