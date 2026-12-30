import json
import sqlite3
from base64 import b64decode
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from docx import Document as make_docx
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pydantic import SecretStr
from pypdf import PdfReader
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import select

from documind.config import Settings
from documind.infrastructure.database import QueryRow
from documind.infrastructure.files import MAX_FILE_SIZE
from documind.infrastructure.gemini import Gemini
from documind.infrastructure.qdrant_store import DIMENSIONS
from documind.main import Services, create_app


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        documind_data_dir=tmp_path,
        qdrant_url="",
        gemini_api_key="",
        seed_demo=True,
        min_relevance_score=0.32,
    )
    with TestClient(create_app(settings)) as test_client:
        login(test_client, "admin")
        yield test_client


def login(client: TestClient, name: str) -> dict:
    passwords = {"admin": "DemoAdmin!2026", "rh": "DemoEditor!2026", "lector": "DemoLector!2026"}
    response = client.post(
        "/api/auth/login",
        json={"email": f"{name}@documind.demo", "password": passwords[name]},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    client.headers["Authorization"] = "Bearer " + result["access_token"]
    return result["profile"]


def workspaces(client: TestClient) -> tuple[str, str]:
    result = client.get("/api/workspaces").json()
    return result[0]["id"], result[1]["id"]


def upload(client: TestClient, workspace: str, filename: str, content: bytes):
    return client.post(
        "/api/documents", data={"workspaceId": workspace}, files={"file": (filename, content)}
    )


def ask(client: TestClient, workspace: str, question: str) -> dict:
    response = client.post("/api/ask", json={"workspaceId": workspace, "question": question})
    assert response.status_code == 200, response.text
    return response.json()


def test_pdf_uses_actual_page_and_exact_excerpt(client: TestClient) -> None:
    workspace, _ = workspaces(client)
    buffer = BytesIO()
    pdf = Canvas(buffer)
    pdf.drawString(60, 730, "Las etiquetas de inventario deben colocarse en la esquina.")
    pdf.showPage()
    line = "El mantenimiento del robot Calipso se realiza cada 37 semanas."
    pdf.drawString(60, 730, line)
    pdf.save()
    response = upload(client, workspace, "Manual del robot.pdf", buffer.getvalue())
    assert response.status_code == 201, response.text
    document = response.json()
    assert document["chunkCount"] == 2
    outcome = ask(client, workspace, "¿Cuándo se realiza el mantenimiento del robot Calipso?")
    assert outcome["grounded"] is True
    citation = outcome["citations"][0]
    assert citation["documentId"] == document["id"]
    assert citation["pageOrSection"] == "Página 2"
    assert citation["pageNumber"] == 2
    assert citation["excerpt"] == line
    downloaded = client.get(f"/api/documents/{document['id']}/file")
    assert downloaded.content == buffer.getvalue()
    assert "attachment" in downloaded.headers["content-disposition"]


def test_sha256_deduplicates_only_within_workspace(client: TestClient) -> None:
    operations, security = workspaces(client)
    content = b"# Bebidas\n\nSe permite agua en las estaciones designadas."
    first = upload(client, operations, "bebidas.md", content)
    repeated = upload(client, operations, "renombrado.txt", content)
    other_workspace = upload(client, security, "renombrado.txt", content)
    assert first.status_code == 201
    assert repeated.status_code == 409
    assert other_workspace.status_code == 201
    assert first.json()["id"] != other_workspace.json()["id"]
    documents = client.get("/api/documents", params={"workspaceId": operations}).json()
    assert len(documents) == 3


def test_grounded_answer_feedback_and_analytics(client: TestClient) -> None:
    operations, _ = workspaces(client)
    result = ask(client, operations, "¿Cuál es el tope de viáticos?")
    assert result["grounded"] is True
    assert result["mode"] == "local"
    assert "$950 MXN" in result["answer"]
    assert "[1]" in result["answer"]
    assert 0 < result["confidence"] <= 1
    citation = result["citations"][0]
    assert citation["pageOrSection"] == "Topes de viáticos nacionales"
    assert citation["pageNumber"] is None
    document = client.get(f"/api/documents/{citation['documentId']}/file")
    assert citation["excerpt"] in document.content.decode("utf-8")
    assert (
        client.post(
            f"/api/queries/{result['queryId']}/feedback", json={"helpful": False}
        ).status_code
        == 204
    )
    services: Services = client.app.state.services
    with services.metadata.sessions() as session:
        row = session.scalar(select(QueryRow).where(QueryRow.id == result["queryId"]))
        assert row is not None and row.helpful is False
    metrics = client.get("/api/analytics").json()
    assert metrics["total_documents"] == 3
    assert metrics["total_queries"] == 1
    assert metrics["grounded_rate"] == 1.0
    assert metrics["most_cited_documents"][0]["documentId"] == citation["documentId"]


@pytest.mark.parametrize(
    "question",
    [
        "¿Cuál es el horario del comedor?",
        "¿Cuál es el tope de viáticos para viajes a Japón?",
        "¿Cuántos días de vacaciones corresponden a becarios?",
    ],
)
def test_unanswerable_questions_are_logged_as_gaps(client: TestClient, question: str) -> None:
    operations, _ = workspaces(client)
    outcome = ask(client, operations, question)
    assert outcome["grounded"] is False
    assert outcome["citations"] == []
    assert outcome["confidence"] == 0
    assert "No encontré información suficiente" in outcome["answer"]
    analytics = client.get("/api/analytics").json()
    assert analytics["grounded_rate"] == 0
    assert analytics["total_gaps"] == 1
    assert analytics["knowledge_gaps"][0]["question"] == question


def test_workspace_isolation_and_clean_deletion(client: TestClient) -> None:
    operations, security = workspaces(client)
    exclusive = b"El protocolo Cobalto exige registrar la bitacora cada 19 horas."
    document = upload(client, security, "cobalto.txt", exclusive).json()
    question = "¿Qué exige el protocolo Cobalto?"
    assert ask(client, operations, question)["grounded"] is False
    assert ask(client, security, question)["grounded"] is True
    services: Services = client.app.state.services
    document_id = document["id"]
    assert any(chunk.document_id == document_id for chunk in services.vectors.chunks(security))
    assert client.delete(f"/api/documents/{document_id}").status_code == 204
    assert client.get(f"/api/documents/{document_id}/file").status_code == 404
    assert not services.files.path(document_id).exists()
    assert not any(chunk.document_id == document_id for chunk in services.vectors.chunks(security))
    assert ask(client, security, question)["grounded"] is False
    assert len(client.get("/api/documents", params={"workspaceId": security}).json()) == 1


def test_docx_section_and_upload_validation(client: TestClient) -> None:
    _, security = workspaces(client)
    buffer = BytesIO()
    docx = make_docx()
    docx.add_heading("Alta de Terminales", level=1)
    docx.add_paragraph("La clave de Terminales es BRISA.")
    docx.save(buffer)
    assert upload(client, security, "terminales.docx", buffer.getvalue()).status_code == 201
    outcome = ask(client, security, "¿Cuál es la clave de Terminales?")
    assert outcome["citations"][0]["pageOrSection"] == "Alta de Terminales"
    assert upload(client, security, "falso.pdf", b"esto no es un PDF").status_code == 422
    assert upload(client, security, "falso.md", b"\x00").status_code == 422
    assert upload(client, security, "grande.txt", b"a" * (MAX_FILE_SIZE + 1)).status_code == 413


def test_seed_survives_restart_without_recreating_deleted_document(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        documind_data_dir=tmp_path,
        qdrant_url="",
        gemini_api_key="",
        seed_demo=True,
    )
    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        operations, _ = workspaces(client)
        documents = client.get("/api/documents", params={"workspaceId": operations}).json()
        assert client.delete(f"/api/documents/{documents[0]['id']}").status_code == 204
    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        assert workspaces(client)[0] == operations
        assert client.get("/api/analytics").json()["total_documents"] == 2


def test_broad_vacation_question_preserves_seniority_conditions(client: TestClient) -> None:
    operations, _ = workspaces(client)
    result = ask(client, operations, "¿Cuántos días de vacaciones corresponden?")
    assert result["grounded"] is True
    assert "primer año corresponden 12" in result["answer"]
    assert "sexto al décimo año corresponden 22" in result["answer"]


def test_gemini_validates_exact_quotes_and_reuses_embeddings(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        documind_data_dir=tmp_path,
        qdrant_url="",
        gemini_api_key=SecretStr("test-key"),
        seed_demo=True,
    )
    quote = "El tope de viáticos para alimentos en viajes nacionales es de $950 MXN por día."
    lodging = "El tope de hospedaje es de $1,800 MXN por noche, impuestos incluidos."
    natural = "Para tus alimentos en viajes nacionales, puedes gastar hasta $950 MXN al día."
    draft = natural
    question = "¿Cuál es el tope de viáticos?"
    vector = [1.0] + [0.0] * (DIMENSIONS - 1)
    batch_calls = 0
    verification_calls = 0
    valid = True
    supported = True
    relevant = True
    verifier_available = True

    def gemini_response(request: httpx.Request) -> httpx.Response:
        nonlocal batch_calls, verification_calls
        body = json.loads(request.content)
        if request.url.path.endswith(":batchEmbedContents"):
            batch_calls += 1
            assert all(item["taskType"] == "RETRIEVAL_DOCUMENT" for item in body["requests"])
            return httpx.Response(
                200,
                json={
                    "embeddings": [{"values": vector}] * len(body["requests"]),
                },
            )
        if request.url.path.endswith(":embedContent"):
            assert body["taskType"] == "RETRIEVAL_QUERY"
            return httpx.Response(200, json={"embedding": {"values": vector}})
        assert request.url.path.endswith("gemini-2.5-flash:generateContent")
        content = json.loads(body["contents"][0]["parts"][0]["text"])
        if "drafts" in content:
            verification_calls += 1
            assert content["drafts"][0] == {"text": draft, "quote": quote}
            assert set(content) == {"question", "drafts"}
            if not verifier_available:
                return httpx.Response(503)
            payload = {"answers_question": relevant, "supports_draft": supported}
        else:
            sources = content["evidence"]
            assert all("Accesos" not in item["title"] for item in sources)
            source = next(item["source"] for item in sources if quote in item["text"])
            payload = {
                "claims": [
                    {
                        "source": source,
                        "quote": quote if valid else "Cita inventada.",
                        "text": draft,
                    },
                    {"source": source, "quote": lodging, "text": lodging},
                ]
            }
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}],
            },
        )

    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        provider = client.app.state.services.ask.generator
        assert isinstance(provider, Gemini)
        provider.client.close()
        provider.client = httpx.Client(
            base_url="https://example.invalid", transport=httpx.MockTransport(gemini_response)
        )
        workspace, _ = workspaces(client)
        grounded = ask(client, workspace, question)
        assert grounded["mode"] == "gemini"
        assert grounded["grounded"] is True
        assert grounded["answer"] == f"{natural} [1]\n\n{lodging} [2]"
        assert [item["excerpt"] for item in grounded["citations"]] == [quote, lodging]
        draft = natural.replace("950", "999")
        altered_amount = ask(client, workspace, question)
        assert altered_amount["grounded"] and "999" not in altered_amount["answer"]
        assert altered_amount["answer"].startswith(quote)
        draft = "En viajes internacionales puedes gastar hasta $950 MXN al día."
        supported = False
        altered_condition = ask(client, workspace, question)
        assert (
            altered_condition["grounded"] and "internacionales" not in altered_condition["answer"]
        )
        relevant = False
        unrelated = ask(client, workspace, question)
        assert unrelated["grounded"] is False and unrelated["citations"] == []
        verifier_available = False
        unavailable = ask(client, workspace, question)
        assert unavailable["grounded"] and unavailable["answer"].startswith(quote)
        valid = False
        unsupported = ask(client, workspace, question)
        assert unsupported["grounded"] is False
        assert unsupported["citations"] == []
        assert verification_calls == 5
        assert batch_calls == 1


def test_catalog_and_greetings_only_list_authorized_documents_without_gaps(
    client: TestClient,
    monkeypatch,
) -> None:
    operations, security = workspaces(client)
    empty = client.post("/api/workspaces", json={"name": "Archivo vacío"}).json()["id"]

    def unexpected_retrieval(_workspace_id: str) -> list:
        pytest.fail("El catálogo no debe recuperar vectores ni llamar a Gemini.")

    services: Services = client.app.state.services
    with monkeypatch.context() as patch:
        patch.setattr(services.vectors, "chunks", unexpected_retrieval)
        for message in (
            "¡Hola!",
            "Buenos días",
            "Gracias",
            "¿Qué documentos hay en el espacio?",
            "Hola, ¿qué archivos puedo consultar en este espacio?",
        ):
            result = ask(client, operations, message)
            assert result["kind"] == "catalog"
            assert result["queryId"] is None
            assert result["grounded"] is False and result["citations"] == []
            assert "Política de Viáticos y Reembolsos.md" in result["answer"]
            assert "Manual de Vacaciones y Permisos.md" in result["answer"]
            assert "Guía de Seguridad y Accesos" not in result["answer"]
        assert "Todavía no hay documentos" in ask(client, empty, "Lista los documentos")["answer"]
    stats = client.get("/api/analytics").json()
    assert stats["total_queries"] == 0 and stats["total_gaps"] == 0

    # A greeting attached to a substantive question still goes through RAG.
    outcome = ask(client, operations, "Hola, ¿qué documentos hay que entregar para el comedor?")
    assert outcome["kind"] == "query" and outcome["grounded"] is False
    assert client.get("/api/analytics").json()["total_gaps"] == 1
    login(client, "rh")
    result = client.post("/api/ask", json={"workspaceId": security, "question": "Hola"})
    assert result.status_code == 403


def make_scan(*labels: str, first_page_text: str | None = None) -> bytes:
    buffer = BytesIO()
    pdf = Canvas(buffer)
    if first_page_text:
        pdf.drawString(50, 730, first_page_text)
        pdf.showPage()
    for label in labels:
        image = Image.new("RGB", (520, 140), "white")
        ImageDraw.Draw(image).text((20, 40), label, fill="black")
        pdf.drawImage(ImageReader(image), 45, 580)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_protected_routes_require_bearer_token(client: TestClient) -> None:
    workspace, _ = workspaces(client)
    document = client.get("/api/documents", params={"workspaceId": workspace}).json()[0]
    query = ask(client, workspace, "¿Cuál es el tope de viáticos?")
    client.headers.pop("Authorization")
    for method, path in (
        ("GET", "/api/auth/me"),
        ("GET", "/api/users"),
        ("POST", "/api/users"),
        ("PATCH", "/api/users/37449274-b4a7-4fbc-96d2-b86b1768c5f1/workspaces"),
        ("GET", "/api/workspaces"),
        ("POST", "/api/workspaces"),
        ("GET", "/api/documents"),
        ("POST", "/api/documents"),
        ("GET", f"/api/documents/{document['id']}/file"),
        ("DELETE", f"/api/documents/{document['id']}"),
        ("POST", "/api/ask"),
        ("POST", f"/api/queries/{query['queryId']}/feedback"),
        ("GET", "/api/analytics"),
    ):
        result = client.request(method, path)
        assert result.status_code == 401, (method, path, result.text)
        assert result.headers["www-authenticate"] == "Bearer"
    assert (
        client.get("/api/auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
    )
    assert client.get("/health").status_code == 200
    assert client.get("/api/auth/demo").json() == {"enabled": True}


def test_editor_is_restricted_before_vector_retrieval(client: TestClient, monkeypatch) -> None:
    operations, security = workspaces(client)
    security_doc = client.get("/api/documents", params={"workspaceId": security}).json()[0]["id"]
    secured_query = ask(client, security, "¿La autenticación multifactor es obligatoria?")
    same_workspace_query = ask(client, operations, "¿Cuál es el tope de viáticos?")
    assert login(client, "rh")["workspace_ids"] == [operations]
    assert [item["id"] for item in client.get("/api/workspaces").json()] == [operations]
    own_query = ask(client, operations, "¿Cuál es el tope de viáticos?")
    assert own_query["grounded"] is True
    assert (
        client.post(
            f"/api/queries/{own_query['queryId']}/feedback",
            json={
                "helpful": True,
            },
        ).status_code
        == 204
    )
    assert (
        upload(client, operations, "rh.txt", b"El editor puede indexar este documento.").status_code
        == 201
    )
    assert (
        upload(
            client, security, "rh.txt", b"El editor no puede indexar este documento."
        ).status_code
        == 403
    )

    def unexpected_retrieval(_workspace_id: str) -> list:
        pytest.fail("La consulta no autorizada alcanzó el almacén vectorial.")

    monkeypatch.setattr(client.app.state.services.vectors, "chunks", unexpected_retrieval)
    assert (
        client.post(
            "/api/ask",
            json={
                "workspaceId": security,
                "question": "¿Cuál es la política de accesos?",
            },
        ).status_code
        == 403
    )
    assert client.get(f"/api/documents/{security_doc}/file").status_code == 403
    assert client.delete(f"/api/documents/{security_doc}").status_code == 403
    assert client.get("/api/documents", params={"workspaceId": security}).status_code == 403
    for result in (secured_query, same_workspace_query):
        assert (
            client.post(
                f"/api/queries/{result['queryId']}/feedback",
                json={
                    "helpful": True,
                },
            ).status_code
            == 403
        )
    assert client.get("/api/analytics").status_code == 403
    assert client.get("/api/users").status_code == 403


def test_reader_downloads_but_cannot_upload_delete_or_manage(client: TestClient) -> None:
    _, security = workspaces(client)
    document_id = client.get("/api/documents", params={"workspaceId": security}).json()[0]["id"]
    assert login(client, "lector")["workspace_ids"] == [security]
    assert client.get(f"/api/documents/{document_id}/file").status_code == 200
    assert (
        ask(client, security, "¿La autenticación multifactor es obligatoria?")["grounded"] is True
    )
    assert (
        upload(client, security, "nuevo.txt", b"Contenido reservado al editor.").status_code == 403
    )
    assert client.delete(f"/api/documents/{document_id}").status_code == 403
    assert client.post("/api/workspaces", json={"name": "Archivo"}).status_code == 403
    assert client.get("/api/users").status_code == 403


def test_admin_updates_memberships_for_existing_token(client: TestClient) -> None:
    operations, security = workspaces(client)
    admin_header = client.headers["Authorization"]
    result = client.post(
        "/api/users",
        json={
            "email": "analista@example.com",
            "full_name": "Analista de prueba",
            "role": "Reader",
            "password": "TemporalDemo!2026",
            "workspace_ids": [operations],
        },
    )
    assert result.status_code == 201, result.text
    user = result.json()
    assert not {"password", "password_hash"} & user.keys()
    token = client.post(
        "/api/auth/login",
        json={
            "email": "ANALISTA@example.com",
            "password": "TemporalDemo!2026",
        },
    ).json()["access_token"]
    reader_headers = {"Authorization": "Bearer " + token}
    assert client.get("/api/auth/me", headers=reader_headers).json()["workspace_ids"] == [
        operations
    ]
    patch = client.patch(
        f"/api/users/{user['id']}/workspaces",
        json={"workspace_ids": [security]},
        headers={"Authorization": admin_header},
    )
    assert patch.status_code == 200, patch.text
    assert client.get("/api/auth/me", headers=reader_headers).json()["workspace_ids"] == [security]
    assert (
        client.get(
            "/api/documents", params={"workspaceId": operations}, headers=reader_headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/documents", params={"workspaceId": security}, headers=reader_headers
        ).status_code
        == 200
    )


def test_scanned_pdf_rejected_as_problem_json_without_ocr(client: TestClient) -> None:
    operations, _ = workspaces(client)
    result = upload(client, operations, "scan.pdf", make_scan("Escaneo de una guía de seguridad"))
    assert result.status_code == 422, result.text
    assert result.headers["content-type"].startswith("application/problem+json")
    assert "escaneado" in result.json()["detail"] and "GEMINI_API_KEY" in result.json()["detail"]


def test_mixed_pdf_keeps_text_and_reports_skipped_pages(client: TestClient) -> None:
    operations, _ = workspaces(client)
    text = "La auditoría del equipo Estrella ocurre cada 31 días."
    pdf = make_scan("Acta escaneada de respaldo", first_page_text=text)
    response = upload(client, operations, "mixto.pdf", pdf)
    assert response.status_code == 201, response.text
    result = response.json()
    assert "Páginas omitidas (2)" in result["ocrWarning"]
    assert result["ocrPages"] == []
    listing = client.get("/api/documents", params={"workspaceId": operations}).json()
    assert next(item for item in listing if item["id"] == result["id"])["ocrWarning"]
    answer = ask(client, operations, "¿Cuándo ocurre la auditoría del equipo Estrella?")
    assert answer["citations"][0]["pageNumber"] == 1


def test_gemini_ocr_uses_separate_pdf_pages_and_retains_citation(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        documind_data_dir=tmp_path,
        qdrant_url="",
        gemini_api_key=SecretStr("test-gemini-key"),
        seed_demo=True,
    )
    texts = {
        2: "El traslado del equipo Orión se agenda los martes.",
        3: "El mantenimiento del robot Boreal se realiza cada 47 semanas.",
    }
    calls: list[int] = []
    vector = [1.0] + [0.0] * (DIMENSIONS - 1)

    def gemini_response(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith(":batchEmbedContents"):
            return httpx.Response(
                200,
                json={
                    "embeddings": [{"values": vector}] * len(body["requests"]),
                },
            )
        if request.url.path.endswith(":embedContent"):
            return httpx.Response(200, json={"embedding": {"values": vector}})
        parts = body["contents"][0]["parts"]
        if len(parts) == 2:
            number = int(parts[0]["text"].split("física ")[1].split()[0])
            assert parts[1]["inlineData"]["mimeType"] == "application/pdf"
            pages = PdfReader(BytesIO(b64decode(parts[1]["inlineData"]["data"]))).pages
            assert len(pages) == 1 and len(pages[0].images) == 1
            assert pages[0].extract_text().strip() == ""
            calls.append(number)
            data = {"text": texts[number]}
        else:
            content = json.loads(parts[0]["text"])
            if "drafts" in content:
                assert content["drafts"][0]["quote"] == texts[3]
                data = {"answers_question": True, "supports_draft": True}
            else:
                source = next(item for item in content["evidence"] if texts[3] in item["text"])
                assert source["location"] == "Página 3"
                data = {
                    "claims": [
                        {
                            "source": source["source"],
                            "quote": texts[3],
                            "text": texts[3],
                        }
                    ]
                }
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}],
            },
        )

    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        provider = client.app.state.services.ask.generator
        assert isinstance(provider, Gemini)
        provider.client.close()
        provider.client = httpx.Client(
            base_url="https://example.invalid",
            transport=httpx.MockTransport(gemini_response),
        )
        operations, _ = workspaces(client)
        pdf = make_scan(
            texts[2], texts[3], first_page_text="Este instructivo cuenta con un índice."
        )
        response = upload(client, operations, "archivo.pdf", pdf)
        assert response.status_code == 201, response.text
        assert response.json()["ocrPages"] == [2, 3]
        assert response.json()["ocrWarning"] is None
        duplicate = upload(client, operations, "copia.pdf", pdf)
        assert duplicate.status_code == 409
        assert calls == [2, 3]
        answer = ask(client, operations, "¿Cuándo se realiza el mantenimiento del robot Boreal?")
        assert answer["grounded"]
        assert answer["citations"][0]["pageNumber"] == 3
        assert answer["citations"][0]["excerpt"] == texts[3]


def test_migrates_previous_database_without_losing_demo_documents(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None, documind_data_dir=tmp_path, qdrant_url="", gemini_api_key="", seed_demo=True
    )
    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        operations, _ = workspaces(client)
        original = client.get("/api/documents", params={"workspaceId": operations}).json()
        ask(client, operations, "¿Cuál es el tope de viáticos?")
    with sqlite3.connect(tmp_path / "documind.db") as db:
        db.execute("ALTER TABLE documents DROP COLUMN ocr_warning")
        db.execute("ALTER TABLE documents DROP COLUMN ocr_pages")
        db.executescript("""
            CREATE TABLE legacy_queries (
                id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                question TEXT NOT NULL, answer TEXT NOT NULL, grounded BOOLEAN NOT NULL,
                mode TEXT NOT NULL, confidence FLOAT NOT NULL, citations JSON NOT NULL,
                created_at DATETIME NOT NULL, helpful BOOLEAN
            );
            INSERT INTO legacy_queries
                SELECT id, workspace_id, question, answer, grounded, mode, confidence,
                       citations, created_at, helpful FROM queries;
            DROP TABLE queries;
            ALTER TABLE legacy_queries RENAME TO queries;
        """)
        db.execute("DROP TABLE workspace_memberships")
        db.execute("DROP TABLE users")
    with TestClient(create_app(settings)) as client:
        login(client, "admin")
        assert workspaces(client)[0] == operations
        assert client.get("/api/documents", params={"workspaceId": operations}).json() == original
        assert client.get("/api/analytics").json()["total_queries"] == 1
        assert ask(client, operations, "¿Cuál es el tope de viáticos?")["grounded"]


def test_production_requires_a_key_and_supports_a_non_demo_admin(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        documind_data_dir=tmp_path,
        qdrant_url="",
        gemini_api_key="",
        documind_env="production",
        jwt_secret_key="",
        seed_demo=False,
        documind_admin_email="principal@example.com",
        documind_admin_password="DemoControl!2026",
    )
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"), TestClient(create_app(settings)):
        pytest.fail("El backend no debe iniciar en producción sin una clave explícita.")

    configured = settings.model_copy(update={"jwt_secret_key": SecretStr("test-production-" * 3)})
    with TestClient(create_app(configured)) as client:
        assert client.get("/api/auth/demo").json() == {"enabled": False}
        assert (
            client.post(
                "/api/auth/login",
                json={
                    "email": "admin@documind.demo",
                    "password": "DemoAdmin!2026",
                },
            ).status_code
            == 401
        )
        admin = client.post(
            "/api/auth/login",
            json={
                "email": "principal@example.com",
                "password": "DemoControl!2026",
            },
        )
        assert admin.status_code == 200
        assert admin.json()["profile"]["role"] == "Admin"
