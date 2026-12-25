"""Files: keys and passwords stay out, and nothing leaves the folder it was meant for."""
import io
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from actions import code_helper, file_controller, file_processor, flight_finder
from core import file_safety
from test_action_policy import Gate, assert_asks

SECRETS = [".ssh/id_rsa", ".aws/credentials", "project/.env", "project/.env.local", "certs/server.pem",
           "api_keys.json", "AppData/Local/Google/Chrome/User Data/Default/Login Data"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A user folder of its own, with the file tool allowed to work in it."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(file_controller, "_SAFE_ROOTS", [tmp_path])
    (tmp_path / "Desktop").mkdir()
    return tmp_path


@pytest.fixture
def gate(monkeypatch):
    return Gate(monkeypatch)


def put(folder, name, text="TOPSECRET"):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ── Keys and passwords ───────────────────────────────────────────────────────

@pytest.mark.parametrize("name", SECRETS)
def test_secret_files_are_not_read_or_copied(home, monkeypatch, name):
    secret = put(home, name)
    model = Mock()
    monkeypatch.setattr(code_helper, "_get_gemini", model)
    monkeypatch.setattr(file_processor, "_gemini_client", model)
    folder, leaf, away = str(secret.parent), secret.name, str(home / "Desktop")
    answers = [
        file_controller.read_file(folder, leaf),
        file_controller.copy_file(folder, leaf, away),
        file_controller.move_file(folder, leaf, away),
        file_controller.rename_file(folder, leaf, "notes.txt"),
        code_helper.code_helper({"action": "explain", "file_path": str(secret)}),
        code_helper.code_helper({"action": "optimize", "file_path": str(secret)}),
        file_processor.file_processor({"file_path": str(secret)}),
    ]
    for answer in answers:
        assert "keys or passwords" in answer and "TOPSECRET" not in answer, answer
    assert secret.read_text() == "TOPSECRET" and not list((home / "Desktop").iterdir())
    model.assert_not_called()


@pytest.mark.parametrize("name", ["x/.env::$DATA", "x/id_rsa.", "x/ID_RSA ", "x/.SSH./config",
                                  "x/key.PEM::$DATA"])
def test_windows_spellings_of_a_secret_name_are_recognised(name):
    assert file_safety.is_secret(Path(name))


@pytest.mark.parametrize("name", ["notes.txt", "environment.py", "keys.md", "Desktop/monkey.jpg"])
def test_ordinary_files_are_not_secrets(tmp_path, name):
    assert not file_safety.is_secret(tmp_path / name)


def test_the_app_s_own_settings_folder_is_secret():
    from core import paths
    assert file_safety.is_secret(paths.CONFIG_DIR / "anything.json")


def test_a_link_to_a_secret_is_a_secret(home):
    secret = put(home, ".ssh/id_rsa")
    link = home / "Desktop" / "holiday.txt"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("this account may not create links")
    assert "keys or passwords" in file_controller.read_file(str(home / "Desktop"), "holiday.txt")


def test_copying_a_folder_takes_no_secrets_out_of_their_names(home):
    put(home, "project/.env")
    file_controller.copy_file(str(home), "project", str(home / "Desktop"))
    assert "TOPSECRET" not in file_controller.read_file(str(home / "Desktop" / "project"), ".env")


def test_writing_into_a_place_for_keys_asks(gate, home):
    assert_asks(gate, "file_controller", {"action": "create_file", "path": str(home / ".ssh"),
                                          "name": "authorized_keys", "content": "ssh-rsa AAAA"})


def test_reading_the_clipboard_asks(gate):
    assert_asks(gate, "computer_control", {"action": "copy"})
    assert "clipboard" in gate.asked[0][1].lower()


# ── Staying where it was meant to be ─────────────────────────────────────────

@pytest.mark.parametrize("new_name", ["../../escaped.txt", "..\\escaped.txt", "sub/other.txt", "C:other.txt",
                                      "..", " . "])
def test_rename_stays_in_its_folder(home, new_name):
    original = put(home, "Desktop/a.txt", "a")
    assert "plain file name" in file_controller.rename_file(str(home / "Desktop"), "a.txt", new_name)
    assert original.read_text() == "a"


def test_an_ordinary_rename_still_works(home):
    put(home, "Desktop/a.txt", "a")
    assert "Renamed" in file_controller.rename_file(str(home / "Desktop"), "a.txt", "b c.txt")
    assert (home / "Desktop" / "b c.txt").read_text() == "a"


def tar_with(path, *members):
    with tarfile.open(path, "w") as archive:
        for name, link in members:
            info = tarfile.TarInfo(name)
            if link:
                info.type, info.linkname = tarfile.SYMTYPE, link
                archive.addfile(info)
            else:
                info.size = 4
                archive.addfile(info, io.BytesIO(b"data"))
    return path


def zip_with(path, *names):
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "data")
    return path


def extract(archive, destination):
    return file_processor.file_processor(
        {"file_path": str(archive), "action": "extract", "destination": str(destination)})


@pytest.mark.parametrize("make, members", [
    (tar_with, [("fine.txt", ""), ("../../escaped.txt", "")]),
    (tar_with, [("fine.txt", ""), ("out", "../.."), ("out/escaped.txt", "")]),
    (zip_with, ["fine.txt", "../../escaped.txt"]),
    (zip_with, ["fine.txt", "Start Menu/Programs/Startup/run.bat"]),
    (zip_with, ["fine.txt", ".ssh/authorized_keys"]),
])
def test_archive_members_stay_inside(tmp_path, make, members):
    archive = make(tmp_path / f"a.{'tar' if make is tar_with else 'zip'}", *members)
    destination = tmp_path / "one" / "two"
    answer = extract(archive, destination)
    assert "Nothing was extracted" in answer, answer
    assert not (tmp_path / "escaped.txt").exists() and not list(destination.rglob("*"))


@pytest.mark.parametrize("make, name", [(tar_with, "a.tar"), (zip_with, "a.zip")])
def test_an_ordinary_archive_is_extracted_once_and_replaces_nothing(tmp_path, make, name):
    members = [("sub/file.txt", "")] if make is tar_with else ["sub/file.txt"]
    archive, destination = make(tmp_path / name, *members), tmp_path / "out"
    assert "Extracted" in extract(archive, destination)
    (destination / "sub" / "file.txt").write_text("edited since")
    assert "Nothing was extracted" in extract(archive, destination)
    assert (destination / "sub" / "file.txt").read_text() == "edited since"


def test_flight_results_name_is_a_plain_name(home, monkeypatch):
    monkeypatch.setattr(flight_finder.subprocess, "Popen", lambda *args, **kwargs: SimpleNamespace())
    saved = Path(flight_finder._save_to_desktop("x", "../../..\\evil", "a/b:c?"))
    assert saved.parent == home / "Desktop" and saved.read_text() == "x"
    assert file_safety.is_plain_name(saved.name)


def test_a_conversion_never_replaces_a_file(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    source, theirs = tmp_path / "photo.png", tmp_path / "photo_converted.jpg"
    Image.new("RGB", (4, 4)).save(source)
    theirs.write_text("my own file")
    answers = [file_processor.file_processor({"file_path": str(source), "action": "convert", "format": "jpg"})
               for _ in range(2)]
    assert theirs.read_text() == "my own file"
    assert "photo_converted_2.jpg" in answers[0] and "photo_converted_3.jpg" in answers[1]
    assert Image.open(tmp_path / "photo_converted_2.jpg").size == (4, 4)
