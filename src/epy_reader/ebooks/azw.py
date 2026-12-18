import contextlib
import os
import shutil
import tempfile
import zipfile

from epy_reader.ebooks.base import MAX_BOOK_FILE_BYTES
from epy_reader.ebooks.epub import Epub
from epy_reader.tools import unpack_kindle_book


class Azw(Epub):
    def __init__(self, fileepub):
        self.path = os.path.abspath(fileepub)
        if os.path.getsize(self.path) > MAX_BOOK_FILE_BYTES:
            raise ValueError("AZW exceeds the input file size limit.")
        self.tmpdir = tempfile.mkdtemp(prefix="epy-")
        basename, _ = os.path.splitext(os.path.basename(self.path))
        self.tmpepub = os.path.join(self.tmpdir, "mobi8", basename + ".epub")

    def initialize(self):
        with contextlib.redirect_stdout(None):
            unpack_kindle_book(self.path, self.tmpdir, epubver="A", use_hd=True)
        self.file = zipfile.ZipFile(self.tmpepub, "r")
        Epub.initialize(self)

    def cleanup(self) -> None:
        ebook_file = getattr(self, "file", None)
        if isinstance(ebook_file, zipfile.ZipFile):
            ebook_file.close()
        shutil.rmtree(self.tmpdir)
        return
