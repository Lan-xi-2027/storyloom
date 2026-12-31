import io
import zipfile
from xml.sax.saxutils import escape

from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.services.articles import decode_text, extract_docx_text
from tests.test_bootstrap import demo_config


def make_docx(*paragraphs: str, table: list[list[str]] | None = None) -> bytes:
    """Build a minimal Word document without python-docx."""
    body = []
    for paragraph in paragraphs:
        body.append(f"<w:p><w:r><w:t>{escape(paragraph)}</w:t></w:r></w:p>")
    if table:
        rows = []
        for row in table:
            cells = "".join(
                f"<w:tc><w:p><w:r><w:t>{escape(cell)}</w:t></w:r></w:p></w:tc>" for cell in row
            )
            rows.append(f"<w:tr>{cells}</w:tr>")
        body.append(f"<w:tbl>{''.join(rows)}</w:tbl>")
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body)}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def test_docx_extraction_needs_no_extra_packages():
    content = make_docx(
        "Chapter One",
        "She opened the door.",
        table=[["Name", "Age"], ["Mara", "22"]],
    )
    text, fmt = decode_text(content, "chapter.docx")
    assert fmt == "text"
    assert "Chapter One" in text
    assert "She opened the door." in text
    assert "Name | Age" in text
    assert "Mara | 22" in text


def test_docx_extraction_handles_line_breaks_and_ignores_tabs_in_properties():
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p>"
        '<w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
        "<w:r><w:t>first</w:t><w:br/><w:t>second</w:t></w:r>"
        "</w:p></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
    assert extract_docx_text(buffer.getvalue()) == "first\nsecond"


def test_import_rejects_legacy_doc_and_broken_docx():
    for content, filename in (
        (b"old binary", "story.doc"),
        (b"not a zip", "story.docx"),
    ):
        try:
            decode_text(content, filename)
        except ValueError as exc:
            assert str(exc)
        else:  # pragma: no cover - failure path
            raise AssertionError(f"{filename} should have been rejected")


def test_single_import_accepts_chinese_docx_filename(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.post(
            "/api/articles/import",
            files={
                "file": (
                    "第一章 雪夜.docx",
                    make_docx("第一章 雪夜", "雪落了下来。"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert response.status_code == 201, response.text
        article = response.json()
        assert article["title"] == "第一章 雪夜"
        assert "雪落了下来。" in article["content"]
        assert article["format"] == "text"


def test_single_import_keeps_chinese_filename_for_title_fallback(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.post(
            "/api/articles/import",
            files={"file": ("我的笔记.txt", b"", "text/plain")},
        )
        assert response.status_code == 201, response.text
        assert response.json()["title"] == "我的笔记"


def test_batch_import_reports_successes_and_failures(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.post(
            "/api/articles/import-batch",
            files=[
                ("files", ("alpha.md", b"# Alpha\n\nFirst body.", "text/markdown")),
                ("files", ("beta.txt", b"Beta body.", "text/plain")),
                (
                    "files",
                    (
                        "gamma.docx",
                        make_docx("Gamma", "Third body."),
                        "application/octet-stream",
                    ),
                ),
                ("files", ("legacy.doc", b"old binary", "application/msword")),
                ("files", ("broken.docx", b"not a zip", "application/octet-stream")),
            ],
        )
        assert response.status_code == 201, response.text
        payload = response.json()
        titles = [item["title"] for item in payload["imported"]]
        assert titles == ["Alpha", "Beta body.", "Gamma"]
        failed = {item["filename"]: item["error"] for item in payload["failed"]}
        assert ".docx" in failed["legacy.doc"]
        assert "valid" in failed["broken.docx"]
        listed = client.get("/api/articles").json()["items"]
        assert {"Alpha", "Beta body.", "Gamma"} <= {item["title"] for item in listed}


def test_batch_import_limits_file_count(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.post(
            "/api/articles/import-batch",
            files=[("files", (f"note-{index}.txt", b"text", "text/plain")) for index in range(51)],
        )
        assert response.status_code == 422
        assert "50" in response.json()["detail"]
