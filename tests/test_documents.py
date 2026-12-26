"""Documents: reading with locations, quoted answers, tables without pandas, comparison and export.

The files are real PDF, Word, Excel and CSV files made here; only the AI's replies are stand-ins.
"""
import json
import zipfile

import pytest

from actions import documents as tool
from actions import file_processor
from core import legacy_policy, llm_task
from core.documents import answers, export, extract, library, tables

ROWS = [["region", "sales", "code"], ["north", "1,200", "007"], ["south", "300", "012"], ["east", "", "100"]]


@pytest.fixture
def csv_file(tmp_path):
    path = tmp_path / "sales.csv"
    path.write_text("\n".join(",".join(f'"{c}"' for c in row) for row in ROWS), encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "folder", lambda: tmp_path / "exports")
    return tmp_path


def reply_with(monkeypatch, *replies):
    asked = []

    def ask(prompt, **options):
        asked.append(prompt)
        value = replies[min(len(asked), len(replies)) - 1]
        return llm_task.Answer(value if isinstance(value, str) else json.dumps(value), "Claude")

    monkeypatch.setattr(llm_task, "ask", ask)
    return asked




def test_a_pdf_is_read_page_by_page(home, application):
    pytest.importorskip("pdfplumber")
    if application is None:
        pytest.skip("No display to draw with")
    made = export.save("# Report\n\nThe launch is planned for the ninth of March.", "launch", "pdf", home)
    document = extract.read(made)
    assert document.sections[0].where == "page 1" and "ninth of March" in document.text


def test_a_word_file_keeps_its_headings_and_tables(tmp_path):
    word = pytest.importorskip("docx").Document()
    word.add_heading("Budget", 1)
    word.add_paragraph("The budget is fixed for this year.")
    table = word.add_table(rows=2, cols=2)
    for r, row in enumerate([["item", "cost"], ["server", "40"]]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    word.save(tmp_path / "plan.docx")
    document = extract.read(tmp_path / "plan.docx")
    assert [s.where for s in document.sections] == ["Budget", "table 1"]
    assert document.tables[0].rows == [["item", "cost"], ["server", "40"]]


def test_each_sheet_of_a_workbook_is_a_table(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.title = "Q1"
    for row in [["a", "b"], [1, None], [3, "x"]]:
        book.active.append(row)
    book.create_sheet("Q2").append(["only"])
    book.save(tmp_path / "book.xlsx")
    document = extract.read(tmp_path / "book.xlsx")
    assert [t.where for t in document.tables] == ["sheet Q1", "sheet Q2"]
    assert document.tables[0].rows == [["a", "b"], ["1", ""], ["3", "x"]]


def test_keys_huge_archives_and_damaged_files_are_refused(tmp_path, monkeypatch):
    secret = tmp_path / ".env"
    secret.write_text("TOKEN=x")
    with pytest.raises(extract.DocumentError):
        extract.read(secret)
    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "0" * 2000)
    monkeypatch.setattr(extract, "MAX_UNPACKED", 1000)
    with pytest.raises(extract.DocumentError, match="unpacks"):
        extract.read(bomb)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 nonsense")
    with pytest.raises(extract.DocumentError):
        extract.read(broken)
    picture = tmp_path / "scan.png"
    picture.write_bytes(b"x")
    with pytest.raises(extract.DocumentError, match="AI provider"):
        extract.read(picture)


def test_numbers_are_recognised_and_text_is_not():
    assert [tables.number(v) for v in ("1,200", "-3.5", "1e3", "007")] == [1200, -3.5, 1000, 7]
    assert all(tables.number(v) is None for v in ("", "12a", "1.2.3", "nan", "inf", "1,20"))


def test_statistics_filter_and_sort(csv_file):
    rows = extract.read(csv_file).tables[0].rows
    assert rows == ROWS
    assert "total 1500" in tables.stats(rows) and "region: 3 filled, 3 different" in tables.stats(rows)
    assert [r[0] for r in tables.filtered(rows, "Sales", "500", "gt")[1:]] == ["north"]
    assert [r[0] for r in tables.sorted_by(rows, "sales")[1:]] == ["south", "north", "east"]
    assert [r[0] for r in tables.sorted_by(rows, "sales", False)[1:]] == ["north", "south", "east"]
    with pytest.raises(extract.DocumentError, match="columns are"):
        tables.filtered(rows, "missing", "1")


def test_saved_tables_keep_leading_zeros_and_run_no_formulas(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    rows = [["name", "v"], ["=HYPERLINK(1)", "007"], ["-5", "12"], ["@cmd", "+A1"]]
    out = tables.write(rows, tmp_path / "out.csv")
    assert "'=HYPERLINK(1)" in out.read_text(encoding="utf-8-sig") and "\n-5,12" in out.read_text(encoding="utf-8-sig")
    sheet = openpyxl.load_workbook(tables.write(rows, tmp_path / "out.xlsx")).active
    assert sheet["A2"].data_type == "s" and sheet["B2"].value == "007" and sheet["B3"].value == 12
    with pytest.raises(FileExistsError):
        tables.write(rows, out)


@pytest.mark.parametrize("action, params, said", [
    ("info", {}, "Rows: 3, Columns: 3"),
    ("stats", {}, "total 1500"),
    ("filter", {"column": "sales", "value": "500", "condition": "lt"}, "1 rows match"),
    ("sort", {"column": "region"}, "Sorted by 'region'"),
    ("to_json", {}, "Converted to JSON"),
    ("to_excel", {}, "Converted to XLSX"),
])
def test_the_file_processor_handles_csv_without_pandas(csv_file, monkeypatch, action, params, said):
    import sys
    monkeypatch.setitem(sys.modules, "pandas", None)  # the installed app has no pandas
    result = file_processor.file_processor({"file_path": str(csv_file), "action": action, **params})
    assert said in result
    assert csv_file.read_text(encoding="utf-8").startswith('"region"')


def test_analysis_goes_to_the_chosen_ai_with_the_data_marked(csv_file, monkeypatch):
    asked = reply_with(monkeypatch, "North sells most.")
    result = file_processor.file_processor({"file_path": str(csv_file), "action": "analyze"})
    assert "North sells most." in result and "Claude" in result
    assert "OUTSIDE DATA" in asked[0] and "total 1500" in asked[0]


def test_only_quotes_that_are_really_there_are_shown(tmp_path, monkeypatch):
    path = tmp_path / "policy.md"
    path.write_text("# Leave\nStaff receive twenty days of paid leave each year.\n# Travel\nBook the cheapest fare.")
    document = extract.read(path)
    reply_with(monkeypatch, {"answer": "Twenty days.", "quotes": [
        {"passage": 1, "text": "twenty days of paid leave"}, {"passage": 1, "text": "thirty days of paid leave"},
        {"passage": 9, "text": "twenty days of paid leave"}, {"passage": 0, "text": "Book the cheapest fare"}]})
    result = answers.ask([document], "How many days of paid leave?")
    assert result["quotes"] == [("policy.md", "Leave", "twenty days of paid leave")] and result["verified"]
    assert "policy.md, Leave" in answers.describe(result)
    reply_with(monkeypatch, {"answer": "Ten.", "quotes": [{"passage": 1, "text": "ten days of unpaid leave"}]})
    assert "unverified" in answers.describe(answers.ask([document], "leave?"))


def test_a_long_document_is_read_in_parts(tmp_path, monkeypatch):
    path = tmp_path / "long.txt"
    path.write_text(("word " * 20 + "\n") * 600, encoding="utf-8")
    asked = reply_with(monkeypatch, "points")
    answers.summarize(extract.read(path))
    assert len(asked) == 4 and "notes on the parts" in asked[-1]


def test_two_versions_are_compared_line_by_line(tmp_path, monkeypatch):
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text("Price is 10\nDelivery in a week\n")
    new.write_text("Price is 12\nDelivery in a week\n")
    reply_with(monkeypatch, "The price went up.")
    report = answers.compare(extract.read(old), extract.read(new))
    assert "Price is 10" in report and "Price is 12" in report and "The price went up." in report
    assert "The text is the same." in answers.compare(extract.read(old), extract.read(old))


def test_the_list_holds_paths_and_the_tool_works_through_it(home, csv_file):
    assert "Added sales.csv" in tool.handle({"action": "add", "file": str(csv_file)})
    assert library.find("sales")["path"] == str(csv_file)
    assert "north" in tool.handle({"action": "search", "query": "north"})
    assert "3 rows" in tool.handle({"action": "tables", "file": "sales.csv"})
    saved = tool.handle({"action": "export_table", "file": "sales", "format": "json"})
    assert saved.startswith("Saved: ") and list((home / "exports").glob("*.json"))
    assert library.latest(str(csv_file.parent), "sales.csv") == csv_file
    assert "file stays" in tool.handle({"action": "remove", "file": "sales"}) and csv_file.exists()
    assert library.entries() == []
    assert "no file" in tool.handle({"action": "read", "file": str(home / "gone.txt")})


def test_export_never_replaces_and_a_pdf_loads_nothing(home, application):
    first, second = export.save("a", "My report!", "md", home), export.save("b", "My report!", "md", home)
    assert first != second and first.read_text() == "a"
    assert export.inert("![x](file:///c:/secret.png)") == "[x](file:///c:/secret.png)"
    with pytest.raises(ValueError):
        export.save("a", "t", "exe", home)


def test_documents_actions_run_without_asking_and_unknown_ones_ask():
    for action in tool.TOOL["parameters"]["properties"]["action"]["enum"]:
        assert legacy_policy._reasons_to_ask("documents", action, {}) is None
    assert legacy_policy._reasons_to_ask("documents", "delete", {}) == []
