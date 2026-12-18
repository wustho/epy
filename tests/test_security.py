import os
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

import epy_reader.config as config_module
import epy_reader.ebooks.epub as epub_module
from epy_reader.config import Config
from epy_reader.ebooks import url as url_module
from epy_reader.ebooks.epub import Epub
from epy_reader.lib import resolve_inside
from epy_reader.reader import build_command
from epy_reader.state import State


def test_build_command_keeps_data_as_one_argument():
    word = "word; touch /tmp/epy-injected"
    assert build_command("dictionary --plain", word) == ["dictionary", "--plain", word]


def test_build_command_rejects_empty_command():
    with pytest.raises(ValueError):
        build_command("  ", "word")


def test_url_rejects_non_http_schemes():
    with pytest.raises(ValueError, match="Only HTTP and HTTPS"):
        url_module._validated_target("file:///etc/passwd")


def test_url_accepts_local_http_and_https_targets():
    assert url_module._validated_target("http://127.0.0.1:8080/book?q=1") == (
        "http",
        8080,
        "/book?q=1",
    )
    assert url_module._validated_target("https://reader.local/book") == (
        "https",
        443,
        "/book",
    )


def test_url_response_size_is_limited(monkeypatch):
    class FakeResponse:
        headers = {}

        def __init__(self):
            self.body = b"four"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def getcode(self):
            return 200

        def read(self, size):
            chunk, self.body = self.body[:size], self.body[size:]
            return chunk

    class FakeOpener:
        def open(self, request, timeout):
            return FakeResponse()

    monkeypatch.setattr(url_module, "build_opener", lambda *handlers: FakeOpener())
    with pytest.raises(ValueError, match="size limit"):
        url_module._fetch_once("http://example.test/book", 3)


def test_url_redirects_are_limited_and_followed(monkeypatch):
    requests = []

    def fetch_once(url, max_bytes):
        requests.append(url)
        if url == "https://example.test/start":
            return 302, "/book", b""
        return 200, "", b"book"

    monkeypatch.setattr(url_module, "_fetch_once", fetch_once)
    assert url_module._fetch("https://example.test/start", 1024) == b"book"
    assert requests == ["https://example.test/start", "https://example.test/book"]


def test_url_rejects_too_many_redirects(monkeypatch):
    monkeypatch.setattr(
        url_module,
        "_fetch_once",
        lambda url, max_bytes: (302, "/again", b""),
    )
    with pytest.raises(OSError, match="maximum number of redirects"):
        url_module._fetch("https://example.test/start", 1024)


def test_url_allows_redirect_from_https_to_http(monkeypatch):
    requests = []

    def fetch_once(url, max_bytes):
        requests.append(url)
        if url == "https://example.test/start":
            return 302, "http://example.test/book", b""
        return 200, "", b"book"

    monkeypatch.setattr(url_module, "_fetch_once", fetch_once)
    assert url_module._fetch("https://example.test/start", 1024) == b"book"
    assert requests == ["https://example.test/start", "http://example.test/book"]


def test_url_allows_redirect_to_private_address(monkeypatch):
    requests = []

    def fetch_once(url, max_bytes):
        requests.append(url)
        if url == "http://example.test/start":
            return 302, "http://127.0.0.1/private", b""
        return 200, "", b"book"

    monkeypatch.setattr(url_module, "_fetch_once", fetch_once)
    assert url_module._fetch("http://example.test/start", 1024) == b"book"
    assert requests == ["http://example.test/start", "http://127.0.0.1/private"]


def test_url_honors_http_proxy_environment(monkeypatch):
    requests = []

    class ProxyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"proxied")

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), ProxyHandler)
    thread = Thread(target=server.serve_forever)
    thread.start()
    proxy_url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("http_proxy", proxy_url)
    monkeypatch.setenv("HTTP_PROXY", proxy_url)
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.delenv("ALL_PROXY", raising=False)
    try:
        url = "http://example.invalid/book"
        assert url_module._fetch(url, 1024) == b"proxied"
        assert requests == [url]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_epub_rejects_traversal_member_names(tmp_path):
    archive_path = tmp_path / "unsafe.epub"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../outside.txt", "not extracted")

    with pytest.raises(ValueError, match="unsafe or duplicate"):
        Epub(str(archive_path))


def test_epub_rejects_oversized_input(tmp_path, monkeypatch):
    archive_path = tmp_path / "book.epub"
    archive_path.write_bytes(b"not an epub")
    monkeypatch.setattr(epub_module, "MAX_BOOK_FILE_BYTES", 1)

    with pytest.raises(ValueError, match="input file size limit"):
        Epub(str(archive_path))


def test_epub_member_reads_enforce_size_limit(tmp_path):
    archive_path = tmp_path / "book.epub"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("page.xhtml", "long")

    ebook = Epub(str(archive_path))
    try:
        with pytest.raises(ValueError, match="size limit"):
            ebook._read_member("page.xhtml", 3)
    finally:
        ebook.cleanup()


def test_corrupt_epub_member_retries_are_bounded(tmp_path, monkeypatch):
    archive_path = tmp_path / "book.epub"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("page.xhtml", "text")

    ebook = Epub(str(archive_path))
    attempts = []

    def fail_read(*args, **kwargs):
        attempts.append(None)
        raise zlib.error("corrupt member")

    monkeypatch.setattr(ebook, "_read_member", fail_read)
    try:
        with pytest.raises(zlib.error):
            ebook.get_raw_text("page.xhtml")
        assert len(attempts) == 3
    finally:
        ebook.cleanup()


def test_resolve_inside_rejects_traversal(tmp_path):
    root = tmp_path / "converted"
    root.mkdir()
    with pytest.raises(ValueError, match="traversal"):
        resolve_inside(str(root), "../outside.txt")


@pytest.mark.skipif(os.name != "posix", reason="Unix permission check")
def test_config_files_are_private(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", "")

    Config()
    State()

    config_dir = tmp_path / ".epy"
    assert config_dir.stat().st_mode & 0o777 == 0o700
    assert (config_dir / "configuration.json").stat().st_mode & 0o777 == 0o600
    assert (config_dir / "states.db").stat().st_mode & 0o777 == 0o600


def test_config_rejects_wrongly_typed_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", "")
    config = Config()
    with open(config.filepath, "w") as file:
        file.write('{"Setting":{"MouseSupport":"yes"},"Keymap":{}}')

    with pytest.raises(ValueError, match="MouseSupport"):
        Config()


def test_config_save_is_atomic_on_write_error(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", "")
    config = Config()
    with open(config.filepath) as file:
        original = file.read()

    def fail_dump(*args, **kwargs):
        raise OSError("write failed")

    monkeypatch.setattr(config_module.json, "dump", fail_dump)
    with pytest.raises(OSError, match="write failed"):
        config.save({"Setting": {}, "Keymap": {}})

    with open(config.filepath) as file:
        assert file.read() == original
    assert not list((tmp_path / ".epy").glob(".configuration-*"))
