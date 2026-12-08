import json
import sys
import xml.etree.ElementTree as ET
from io import BytesIO
from zipfile import ZipFile

from pypdf import PdfReader

MAX_BYTES = 2 * 1024 * 1024
MAX_PASSAGES = 35
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract(source: bytes, kind: str) -> list[tuple[str, str]]:
    if kind == "pdf":
        if not source.startswith(b"%PDF-"):
            raise ValueError
        document = PdfReader(BytesIO(source), strict=True)
        if document.is_encrypted or not 1 <= len(document.pages) <= MAX_PASSAGES:
            raise ValueError
        blocks = [(f"Page {n}", page.extract_text()) for n, page in enumerate(document.pages, 1)]
    elif kind == "docx":
        with ZipFile(BytesIO(source)) as archive:
            document = archive.getinfo("word/document.xml")
            if document.file_size > MAX_BYTES or len(archive.infolist()) > 100:
                raise ValueError
            with archive.open(document) as xml_source:
                content = xml_source.read(MAX_BYTES + 1).decode("utf-8-sig")
            if len(content) > MAX_BYTES or "<!DOCTYPE" in content.upper() or "<!ENTITY" in content.upper():
                raise ValueError
            root = ET.fromstring(content)
        if root.tag != f"{WORD_NS}document":
            raise ValueError
        blocks = [
            (f"Paragraph {n}", "".join(node.text or "" for node in paragraph.iter(f"{WORD_NS}t")))
            for n, paragraph in enumerate(root.iter(f"{WORD_NS}p"), 1)
        ]
    else:
        raise ValueError
    result = [(location, " ".join(text.split())) for location, text in blocks if text and text.strip()]
    if not result or len(result) > MAX_PASSAGES or any(len(text) > 2500 for _, text in result):
        raise ValueError
    return result


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024,) * 2)
    try:
        content = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError
        print(json.dumps(extract(content, sys.argv[1])))
    except Exception:
        raise SystemExit(1) from None
