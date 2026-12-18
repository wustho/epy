import contextlib
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from typing import Tuple, Union

from epy_reader.ebooks.base import MAX_BOOK_FILE_BYTES
from epy_reader.ebooks.epub import MAX_ARCHIVE_MEMBER_BYTES, MAX_IMAGE_BYTES, MAX_XML_BYTES, Epub
from epy_reader.lib import resolve_inside
from epy_reader.models import BookMetadata
from epy_reader.tools import unpack_kindle_book


def read_limited_file(path: str, max_bytes: int) -> bytes:
    with open(path, "rb") as file:
        content = file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise ValueError(f"Converted book member exceeds the size limit: {path}")
    return content


class Mobi(Epub):
    def __init__(self, filemobi: str):
        self.path = os.path.abspath(filemobi)
        if os.path.getsize(self.path) > MAX_BOOK_FILE_BYTES:
            raise ValueError("MOBI exceeds the input file size limit.")
        self.file = tempfile.mkdtemp(prefix="epy-")

        # populate these attribute
        # by calling self.initialize()
        self.root_filepath: str
        self.root_dirpath: str

    def get_meta(self) -> BookMetadata:
        content_opf = ET.ElementTree(
            ET.fromstring(
                read_limited_file(os.path.join(self.root_dirpath, "content.opf"), MAX_XML_BYTES)
            )
        )
        return Epub._get_metadata(content_opf)

    def initialize(self) -> None:
        assert isinstance(self.file, str)

        with contextlib.redirect_stdout(None):
            unpack_kindle_book(self.path, self.file, epubver="A", use_hd=True)
            # TODO: add cleanup here

        self.root_dirpath = os.path.join(self.file, "mobi7")
        self.toc_path = os.path.join(self.root_dirpath, "toc.ncx")
        version = "2.0"

        content_opf = ET.ElementTree(
            ET.fromstring(
                read_limited_file(os.path.join(self.root_dirpath, "content.opf"), MAX_XML_BYTES)
            )
        )

        contents = Epub._get_contents(content_opf)
        if len(contents) > 10000:
            raise ValueError("Converted book contains too many content entries.")
        self.contents = tuple(resolve_inside(self.root_dirpath, content) for content in contents)

        toc = ET.fromstring(read_limited_file(self.toc_path, MAX_XML_BYTES))
        self.toc_entries = Epub._get_tocs(toc, version, contents)  # *self.contents (absolute path)

    def get_raw_text(self, content_path: Union[str, ET.Element]) -> str:
        assert isinstance(content_path, str)
        safe_path = resolve_inside(self.root_dirpath, content_path)
        return read_limited_file(safe_path, MAX_ARCHIVE_MEMBER_BYTES).decode("utf8")

    def get_img_bytestr(self, impath: str) -> Tuple[str, bytes]:
        # TODO: test on windows
        # if impath "Images/asdf.png" is problematic
        image_path = resolve_inside(self.root_dirpath, impath)
        return impath, read_limited_file(image_path, MAX_IMAGE_BYTES)

    def cleanup(self) -> None:
        assert isinstance(self.file, str)
        shutil.rmtree(self.file)
        return
