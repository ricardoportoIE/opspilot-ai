from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile

from conftest import FIXED_TIME
from opspilot.models import PolicyChunk, PolicyVersion
from opspilot.policies import policy_clauses
from sqlalchemy import select

UPLOAD = "/api/v1/policy-document-imports?property_code=YORK&rate_plan=flexible&notice_hours=24"
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def word_file():
    buffer = BytesIO()
    paragraphs = [*policy_clauses("flexible", 24).values(), "Contact the reservations desk for support."]
    with ZipFile(buffer, "w") as archive:
        body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in paragraphs)
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f"<w:body>{body}</w:body></w:document>")
    return buffer.getvalue()


def test_import_is_scoped_and_publication_keeps_only_verified_source_anchors(client, db, login):
    headers = {"Content-Type": WORD_TYPE, "X-Document-Name": "Winter-policy.docx"}
    assert client.post(UPLOAD, headers={**login(), **headers}, content=word_file()).status_code == 403
    admin = login("policy.admin")
    response = client.post(UPLOAD, headers={**admin, **headers}, content=word_file())
    assert response.status_code == 201
    preview = response.json()
    assert "[standard-refund]" in preview["markdown"]
    assert "[exception-review]" in preview["markdown"]
    begins = FIXED_TIME + timedelta(days=3)
    draft = {
        "property_code": "YORK", "rate_plan": "flexible", "label": "word-import-24",
        "title": "Imported policy", "visibility": "property", "refund_notice_hours": 24,
        "effective_from": begins.isoformat(), "document_import_id": preview["id"],
        "markdown": preview["markdown"].replace("Contact the reservations desk for support.", "Local editorial addition."),
    }
    assert client.post("/api/v1/policy-versions", json={**draft, "property_code": "BATH"}, headers=admin).status_code == 404
    result = client.post("/api/v1/policy-versions", json=draft, headers=admin)
    assert result.status_code == 201
    version_id = result.json()["id"]
    assert db.get(PolicyVersion, version_id).status == "draft"
    comparison = client.get(f"/api/v1/policy-versions/{version_id}/changes", headers=admin).json()
    assert "standard-refund" in comparison["edited"]
    assert client.post(f"/api/v1/policy-versions/{version_id}/publish?replace_open_window=true",
                       headers=admin).status_code == 200
    chunks = {item.section_id: item for item in db.scalars(select(PolicyChunk).where(PolicyChunk.version_id == version_id))}
    assert chunks["standard-refund"].source_name == "Winter-policy.docx"
    assert chunks["standard-refund"].source_location == "Paragraph 2"
    assert chunks["document-passage-4"].source_location is None
    citation = client.get(f"/api/v1/policies/{version_id}/sections/standard-refund", headers=login()).json()["citation"]
    assert citation["source_name"] == "Winter-policy.docx" and citation["source_location"] == "Paragraph 2"


def test_document_upload_rejects_bad_format_and_invalid_text(client, login):
    admin = login("policy.admin")
    assert client.post(UPLOAD, headers={**admin, "Content-Type": "text/plain"}, content=b"Example").status_code == 415
    assert client.post(UPLOAD, headers={**admin, "Content-Type": "application/pdf"}, content=b"Invalid PDF").status_code == 422
