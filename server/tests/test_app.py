import json
import os
import posixpath
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import voicetranslate.app as app_module
from voicetranslate.app import app, build_extension_archive

TOKEN = "test-access-token-that-is-long-enough"
EXTENSION_ORIGIN = f"chrome-extension://{'a' * 32}"
REQUIRED_EXTENSION_FILES = (
    "LICENSE",
    "manifest.json",
    "service-worker.js",
    "content/content-script.js",
    "offscreen/offscreen.html",
    "offscreen/offscreen.js",
    "offscreen/pcm-worklet.js",
    "popup/popup.css",
    "popup/popup.html",
    "popup/popup.js",
    "shared/caption-layout.js",
    "shared/caption-state.js",
    "shared/deployment-config.js",
    "shared/protocol.js",
    "shared/speech-playback.js",
)


def write_extension_fixture(extension_dir) -> None:
    for relative_name in REQUIRED_EXTENSION_FILES:
        path = extension_dir / relative_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            (
                '{"manifest_version":3,"name":"VoiceTranslate","version":"0.1.0",'
                '"host_permissions":[],"content_security_policy":'
                '{"extension_pages":"script-src \'self\'; object-src \'self\'"}}'
                if relative_name == "manifest.json"
                else (
                    'export const DEFAULT_WEBSOCKET_URL = '
                    '"__VOICETRANSLATE_WEBSOCKET_URL__";'
                    if relative_name == "shared/deployment-config.js"
                    else f"// {relative_name}"
                )
            ),
            encoding="utf-8",
        )


def test_healthz_and_root() -> None:
    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        page = client.get("/").text
        assert "Gateway is running" in page
        assert 'href="/downloads/voicetranslate-extension.zip"' in page
        assert 'href="/guide/api"' in page
        assert 'href="/guide/licensing"' in page
        assert "chrome://extensions" in page
        assert "Install the Chrome extension" in page
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get("/healthz").json() == {"status": "ok"}


def test_api_guide_renders_markdown_without_raw_html(tmp_path, monkeypatch) -> None:
    api_document = tmp_path / "api.md"
    api_document.write_text(
        "# API guide\n\n## Connect\n\nUse `wss://example.test/ws`.\n\n"
        "| Field | Value |\n| --- | --- |\n| format | PCM16 |\n\n"
        "```python\nprint('hello')\n```\n\n<script>alert('xss')</script>\n\n"
        "<img src=x onerror=alert(1)>\n\n"
        "[bad-js](javascript:alert(1)) [bad-data](data:text/html,bad)\n\n"
        "{{PUBLIC_BASE_URL}} {{PUBLIC_HOST}} {{PUBLIC_WEBSOCKET_URL}} "
        "{{ALLOWED_WEBSOCKET_ORIGIN}}\n",
        encoding="utf-8",
    )

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(app_module, "API_DOCUMENT_PATH", api_document)
        response = client.get("/guide/api")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert "<h1>API guide</h1>" in response.text
    assert "<title>API Integration Guide · VoiceTranslate</title>" in response.text
    assert "<h2>Connect</h2>" in response.text
    assert "<code>wss://example.test/ws</code>" in response.text
    assert "<pre><code class=\"language-python\">" in response.text
    assert "<table>" in response.text
    assert "<td>PCM16</td>" in response.text
    assert "<script>" not in response.text
    assert "&lt;script&gt;alert('xss')&lt;/script&gt;" in response.text
    assert "<img" not in response.text
    assert 'href="javascript:' not in response.text
    assert 'href="data:' not in response.text
    assert "https://translate.example.test" in response.text
    assert "translate.example.test" in response.text
    assert "wss://translate.example.test/ws" in response.text
    assert "{{PUBLIC_" not in response.text


def test_api_guide_returns_503_when_document_is_unavailable(
    tmp_path, monkeypatch
) -> None:
    missing_document = tmp_path / "missing.md"

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(app_module, "API_DOCUMENT_PATH", missing_document)
        response = client.get("/guide/api")

    assert response.status_code == 503
    assert response.json() == {"detail": "API guide is unavailable"}


def test_licensing_guide_renders_markdown(tmp_path, monkeypatch) -> None:
    licensing_document = tmp_path / "licensing.md"
    licensing_document.write_text(
        "# Licensing\n\nProject: MIT.\n\n<script>alert('xss')</script>\n",
        encoding="utf-8",
    )

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(
            app_module, "LICENSING_DOCUMENT_PATH", licensing_document
        )
        response = client.get("/guide/licensing")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "<title>Licensing Guide · VoiceTranslate</title>" in response.text
    assert "<h1>Licensing</h1>" in response.text
    assert "Project: MIT." in response.text
    assert "<script>" not in response.text


def test_licensing_guide_returns_503_when_document_is_unavailable(
    tmp_path, monkeypatch
) -> None:
    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(
            app_module, "LICENSING_DOCUMENT_PATH", tmp_path / "missing.md"
        )
        response = client.get("/guide/licensing")

    assert response.status_code == 503
    assert response.json() == {"detail": "Licensing guide is unavailable"}


def test_api_guide_rejects_symlinked_document(tmp_path, monkeypatch) -> None:
    secret = tmp_path / "access-token"
    secret.write_text("must-not-be-published", encoding="utf-8")
    api_document = tmp_path / "api.md"
    api_document.symlink_to(secret)

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(app_module, "API_DOCUMENT_PATH", api_document)
        response = client.get("/guide/api")

    assert response.status_code == 503
    assert "must-not-be-published" not in response.text


@pytest.mark.parametrize(
    "contents",
    [b"x" * (1024 * 1024 + 1), b"# API guide\n\xff"],
    ids=["oversized", "invalid-utf8"],
)
def test_api_guide_rejects_invalid_document(
    tmp_path, monkeypatch, contents: bytes
) -> None:
    api_document = tmp_path / "api.md"
    api_document.write_bytes(contents)

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(app_module, "API_DOCUMENT_PATH", api_document)
        response = client.get("/guide/api")

    assert response.status_code == 503


def test_public_http_redirects_to_https_and_https_has_security_headers() -> None:
    with TestClient(
        app,
        base_url="http://translate.example.test",
        headers={"x-forwarded-proto": "http"},
    ) as client:
        redirect = client.get("/", follow_redirects=False)

    assert redirect.status_code == 308
    assert redirect.headers["location"] == "https://translate.example.test/"

    with TestClient(
        app,
        base_url="http://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        spoofed = client.get("/", follow_redirects=False)

    assert spoofed.status_code == 308

    with TestClient(app, base_url="http://untrusted.example.test:8765") as client:
        assert client.get("/").status_code == 421

    with TestClient(app, base_url="https://translate.example.test:8443") as client:
        assert client.get("/").status_code == 421

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        response = client.get("/")

    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["referrer-policy"] == "no-referrer"


def test_extension_archive_contains_only_runtime_files(tmp_path, monkeypatch) -> None:
    write_extension_fixture(tmp_path)
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "extension.test.js").write_text("// test", encoding="utf-8")

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(client.app.state.settings, "extension_source_dir", tmp_path)
        response = client.get("/downloads/voicetranslate-extension.zip")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "voicetranslate-extension.zip" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    with ZipFile(BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert set(REQUIRED_EXTENSION_FILES) == names
        assert "package.json" not in names
        assert not any(name.startswith("test/") for name in names)


def test_extension_archive_injects_public_endpoint_without_secrets(tmp_path) -> None:
    write_extension_fixture(tmp_path)

    archive_bytes = build_extension_archive(
        tmp_path,
        public_origin="https://voice.example.test",
        public_websocket_url="wss://voice.example.test/ws",
    )

    with ZipFile(BytesIO(archive_bytes)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        deployment_config = archive.read("shared/deployment-config.js").decode()
        all_contents = b"".join(archive.read(name) for name in archive.namelist())

    assert "host_permissions" not in manifest
    assert (
        manifest["content_security_policy"]["extension_pages"]
        == "script-src 'self'; object-src 'self'; connect-src wss://voice.example.test"
    )
    assert '"wss://voice.example.test/ws"' in deployment_config
    assert b"test-access-token-that-is-long-enough" not in all_contents
    assert b"__VOICETRANSLATE_WEBSOCKET_URL__" not in all_contents


def test_extension_archive_supports_nonstandard_https_port(tmp_path) -> None:
    write_extension_fixture(tmp_path)

    archive_bytes = build_extension_archive(
        tmp_path,
        public_origin="https://voice.example.test:8443",
        public_websocket_url="wss://voice.example.test:8443/ws",
    )

    with ZipFile(BytesIO(archive_bytes)) as archive:
        manifest = json.loads(archive.read("manifest.json"))

    assert "host_permissions" not in manifest
    assert "connect-src wss://voice.example.test:8443" in manifest[
        "content_security_policy"
    ]["extension_pages"]


def test_extension_download_fails_when_a_required_file_is_missing(
    tmp_path, monkeypatch
) -> None:
    write_extension_fixture(tmp_path)
    (tmp_path / "service-worker.js").unlink()

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(client.app.state.settings, "extension_source_dir", tmp_path)
        response = client.get("/downloads/voicetranslate-extension.zip")

    assert response.status_code == 503
    assert "service-worker.js" in response.json()["detail"]


def test_extension_download_rejects_symlinked_runtime_files(
    tmp_path, monkeypatch
) -> None:
    write_extension_fixture(tmp_path)
    secret = tmp_path.parent / "access-token"
    secret.write_text("must-not-be-published", encoding="utf-8")
    (tmp_path / "service-worker.js").unlink()
    (tmp_path / "service-worker.js").symlink_to(secret)

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(client.app.state.settings, "extension_source_dir", tmp_path)
        response = client.get("/downloads/voicetranslate-extension.zip")

    assert response.status_code == 503
    assert "service-worker.js" in response.json()["detail"]


def test_extension_archive_refreshes_after_runtime_file_changes(
    tmp_path, monkeypatch
) -> None:
    write_extension_fixture(tmp_path)
    service_worker = tmp_path / "service-worker.js"

    with TestClient(
        app,
        base_url="https://translate.example.test",
        headers={"x-forwarded-proto": "https"},
    ) as client:
        monkeypatch.setattr(client.app.state.settings, "extension_source_dir", tmp_path)
        first = client.get("/downloads/voicetranslate-extension.zip")
        original_stat = service_worker.stat()
        service_worker.write_text("// changed", encoding="utf-8")
        os.utime(
            service_worker,
            ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns + 1_000_000_000),
        )
        second = client.get("/downloads/voicetranslate-extension.zip")

    assert first.content != second.content
    with ZipFile(BytesIO(second.content)) as archive:
        assert archive.read("service-worker.js") == b"// changed"


def test_real_extension_runtime_references_are_in_archive() -> None:
    extension_dir = Path("/extension")
    manifest = json.loads((extension_dir / "manifest.json").read_text(encoding="utf-8"))
    build_arguments = {
        "public_origin": "https://translate.example.test",
        "public_websocket_url": "wss://translate.example.test/ws",
    }
    first_archive = build_extension_archive(extension_dir, **build_arguments)
    assert first_archive == build_extension_archive(extension_dir, **build_arguments)
    with ZipFile(BytesIO(first_archive)) as archive:
        archive_names = set(archive.namelist())
    references = {
        manifest["background"]["service_worker"],
        manifest["action"]["default_popup"],
    }
    for content_script in manifest.get("content_scripts", []):
        references.update(content_script.get("js", []))
        references.update(content_script.get("css", []))

    runtime_reference = re.compile(
        r"""["']([^"':]+\.(?:css|html|js))["']"""
    )
    for relative_name in archive_names:
        if not relative_name.endswith((".html", ".js")):
            continue
        contents = (extension_dir / relative_name).read_text(encoding="utf-8")
        for match in runtime_reference.finditer(contents):
            references.add(
                posixpath.normpath(
                    posixpath.join(posixpath.dirname(relative_name), match.group(1))
                )
            )

    assert references <= archive_names


def test_websocket_announces_audio_contract() -> None:
    with TestClient(app, base_url="https://translate.example.test") as client:
        with client.websocket_connect(
            "wss://translate.example.test/ws",
            headers={"origin": EXTENSION_ORIGIN},
        ) as websocket:
            websocket.send_json(
                {
                    "type": "start",
                    "source_language": "auto",
                    "target_language": "ja",
                    "access_token": TOKEN,
                }
            )

            assert websocket.receive_json() == {
                "type": "ready",
                "sample_rate": 16_000,
                "channels": 1,
                "format": "pcm_s16le",
            }


def test_websocket_rejects_bad_access_token() -> None:
    with TestClient(app, base_url="https://translate.example.test") as client:
        with client.websocket_connect(
            "wss://translate.example.test/ws",
            headers={"origin": EXTENSION_ORIGIN},
        ) as websocket:
            websocket.send_json(
                {
                    "type": "start",
                    "source_language": "auto",
                    "target_language": "ja",
                    "access_token": "wrong-token-that-is-still-long-enough",
                }
            )
            assert websocket.receive_json()["stage"] == "authentication"
            with pytest.raises(WebSocketDisconnect):
                websocket.receive_json()


def test_websocket_rejects_untrusted_browser_origin() -> None:
    with TestClient(app, base_url="https://translate.example.test") as client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                "wss://translate.example.test/ws",
                headers={"origin": "https://evil.example"},
            ):
                pass

    assert exc_info.value.code == 1008


def test_websocket_rejects_malformed_extension_origin() -> None:
    with TestClient(app, base_url="https://translate.example.test") as client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                "wss://translate.example.test/ws",
                headers={"origin": "chrome-extension://not-an-extension-id"},
            ):
                pass

    assert exc_info.value.code == 1008


@pytest.mark.parametrize(
    "websocket_url",
    ["ws://translate.example.test/ws", "wss://translate.example.test:8443/ws"],
)
def test_websocket_rejects_insecure_or_noncanonical_authority(
    websocket_url: str,
) -> None:
    with TestClient(app, base_url="https://translate.example.test") as client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                websocket_url,
                headers={"origin": EXTENSION_ORIGIN},
            ):
                pass

    assert exc_info.value.code == 1008
