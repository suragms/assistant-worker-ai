"""Checking for, downloading and installing a new release. The network is a stand-in."""
import hashlib

import pytest

from core import update

BASE = "https://github.com/suragms/assistant-worker-ai/releases/download/"
SETUP = b"MZ the installer"


def release(tag, *, draft=False, sums=True, host=BASE):
    version = tag.lstrip("v")
    names = [f"AssistantWorker-Setup-{version}.exe"] + (["SHA256SUMS.txt"] if sums else [])
    return {"tag_name": tag, "draft": draft, "body": f"notes for {version}",
            "html_url": "https://github.com/x", "assets": [
                {"name": n, "browser_download_url": f"{host}{tag}/{n}"} for n in names]}


def files(version, content=SETUP, listed=None):
    name = f"AssistantWorker-Setup-{version}.exe"
    sums = f"{listed or hashlib.sha256(SETUP).hexdigest()}  {name}\n".encode()
    return {name: content, "SHA256SUMS.txt": sums}


def web(releases, payload=None):
    def get(url):
        if url == update.API:
            return releases
        return (payload or {})[url.rsplit("/", 1)[1]]
    return get


def test_versions_are_ordered_with_betas_before_the_release():
    order = ["1.1.0-beta.2", "1.2.0-beta.1", "1.2.0-beta.2", "1.2.0-beta.10", "1.2.0", "1.10.0"]
    assert sorted(reversed(order), key=update.version_key) == order


def test_the_newest_complete_published_release_is_offered():
    found = update.check(web([release("v1.3.0-beta.1", draft=True), release("v1.2.0-beta.2", sums=False),
                              release("v1.2.0-beta.3"), release("v1.2.0-beta.2"), release("nonsense")]),
                         current="1.2.0-beta.1")
    assert found.version == "1.2.0-beta.3" and found.notes == "notes for 1.2.0-beta.3"


def test_nothing_is_offered_when_current_and_a_stable_install_is_not_given_betas():
    assert update.check(web([release("v1.2.0")]), current="1.2.0") is None
    assert update.check(web([release("v1.3.0-beta.1")]), current="1.2.0") is None


def test_a_release_whose_files_are_elsewhere_is_refused():
    assert update.check(web([release("v1.3.0", host="https://evil.example/")]), current="1.2.0") is None
    assert update.check(web([release("v1.3.0", host="http://github.com/")]), current="1.2.0") is None


def test_a_download_is_kept_only_when_it_matches_the_listed_checksum(tmp_path):
    found = update.check(web([release("v1.3.0")]), current="1.2.0")
    path = update.download(found, tmp_path, get=web([], files("1.3.0")))
    assert path.read_bytes() == SETUP
    for broken in (files("1.3.0", content=b"changed"), files("1.3.0", listed="0" * 64),
                   {**files("1.3.0"), "SHA256SUMS.txt": b"nothing here"}):
        path.unlink(missing_ok=True)
        with pytest.raises(update.UpdateError):
            update.download(found, tmp_path, get=web([], broken))
        assert list(tmp_path.glob("*.exe")) == [] and list(tmp_path.glob("*.part")) == []


def test_installing_backs_up_first_and_checks_the_file_again(tmp_path, monkeypatch):
    found = update.check(web([release("v1.3.0")]), current="1.2.0")
    path = update.download(found, tmp_path, get=web([], files("1.3.0")))
    done = []
    monkeypatch.setattr(update, "WINDOWS", True)
    monkeypatch.setattr(update.data_control, "backup", lambda folder: done.append("backup"))
    update.install(path, run=lambda args: done.append(args))
    assert done == ["backup", [str(path)]]

    path.write_bytes(b"swapped since")
    done.clear()
    with pytest.raises(update.UpdateError):
        update.install(path, run=lambda args: done.append(args))
    assert done == []


def test_nothing_is_installed_if_the_backup_fails(tmp_path, monkeypatch):
    found = update.check(web([release("v1.3.0")]), current="1.2.0")
    path = update.download(found, tmp_path, get=web([], files("1.3.0")))
    monkeypatch.setattr(update, "WINDOWS", True)

    def fail(folder):
        raise update.data_control.DataError("goals.json is damaged, so no copy was made.")

    monkeypatch.setattr(update.data_control, "backup", fail)
    ran = []
    with pytest.raises(update.UpdateError, match="damaged"):
        update.install(path, run=ran.append)
    assert ran == []


def test_a_network_failure_is_a_clear_message():
    def get(url):
        raise OSError("no route")

    with pytest.raises(update.UpdateError, match="Could not"):
        update.check(get, current="1.2.0")
