import asyncio
import json
import logging
import os
import re
import secrets
import stat
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse
from markdown_it import MarkdownIt
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from .clients import TranslationClient, VoicevoxClient, WhisperClient
from .protocol import StartMessage
from .session import StreamingSession
from .settings import get_settings


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.settings = settings
    app.state.access_token = settings.resolved_access_token()
    app.state.extension_archive = None
    app.state.extension_archive_fingerprint = None
    app.state.connection_slots = asyncio.Semaphore(settings.max_connections)
    app.state.session_slots = asyncio.Semaphore(settings.max_sessions)
    app.state.whisper = WhisperClient(settings.whisper_url, settings.upstream_timeout_seconds)
    app.state.translator = TranslationClient(
        settings.translation_base_url,
        settings.translation_model,
        settings.translation_api_key,
        settings.upstream_timeout_seconds,
    )
    app.state.voicevox = VoicevoxClient(
        settings.voicevox_url,
        settings.speech_timeout_seconds,
        max_audio_bytes=settings.max_speech_audio_bytes,
        speed_scale=settings.voicevox_speed_scale,
    )
    yield
    await app.state.whisper.close()
    await app.state.translator.close()
    await app.state.voicevox.close()


app = FastAPI(title="VoiceTranslate", version="0.1.0", lifespan=lifespan)
API_DOCUMENT_PATH = Path("/docs/api.md")
LICENSING_DOCUMENT_PATH = Path("/docs/licensing.md")
MAX_GUIDE_DOCUMENT_BYTES = 1024 * 1024
MARKDOWN_RENDERER = MarkdownIt("commonmark", {"html": False}).enable("table")


@app.middleware("http")
async def secure_http_responses(request: Request, call_next):
    settings = request.app.state.settings
    request_host = request.url.hostname
    if request.url.path == "/healthz" and request_host in {"127.0.0.1", "localhost"}:
        return await call_next(request)
    if not matches_public_authority(request.url, settings):
        return Response(status_code=421)
    if request.url.scheme != "https":
        redirect_url = f"{settings.public_origin}{request.url.path}"
        if request.url.query:
            redirect_url = f"{redirect_url}?{request.url.query}"
        return RedirectResponse(redirect_url, status_code=308)

    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


def matches_public_authority(url, settings) -> bool:
    """Match a normalized URL authority against the configured public origin."""
    try:
        hostname = (url.hostname or "").removeprefix("[").removesuffix("]").lower()
        port = url.port or (
            443 if url.scheme in {"https", "wss"} else settings.public_port
        )
    except ValueError:
        return False
    return hostname == settings.public_hostname and port == settings.public_port


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
async def index() -> HTMLResponse:
    return HTMLResponse(
        """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>VoiceTranslate</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#f4f7ff;font-family:system-ui,sans-serif;line-height:1.65}
main{width:min(760px,calc(100% - 32px));margin:0 auto;padding:64px 0 80px}.eyebrow{color:#77e3b3;font-weight:750;letter-spacing:.08em;text-transform:uppercase}
h1{margin:.15em 0;font-size:clamp(2.3rem,8vw,4.8rem);line-height:1.05;letter-spacing:-.055em}.lead{max-width:620px;color:#bdc8e3;font-size:1.1rem}
.actions{display:flex;flex-wrap:wrap;gap:12px;margin:32px 0}.button{display:inline-block;border-radius:12px;padding:13px 20px;background:#6d5dfc;color:white;font-weight:750;text-decoration:none;box-shadow:0 12px 36px #6d5dfc42}.button.secondary{background:#19233d;box-shadow:none}
.status{display:inline-flex;align-items:center;gap:8px;color:#77e3b3}.status:before{content:'';width:9px;height:9px;border-radius:50%;background:currentColor;box-shadow:0 0 18px currentColor}
section{margin-top:48px;padding:28px;border:1px solid #273453;border-radius:18px;background:#111a30}h2{margin-top:0;font-size:1.35rem}ol{padding-left:1.35rem}li+li{margin-top:12px}
code{background:#202c49;padding:.18rem .42rem;border-radius:5px;color:#dce5ff}.note{color:#91a0c2;font-size:.94rem}footer{margin-top:36px;color:#7180a3;font-size:.86rem}
</style></head>
<body><main><p class="eyebrow">Local speech translation</p><h1>VoiceTranslate</h1>
<p class="lead">Transcribe and translate audio from the current Chrome tab locally, then deliver compact captions and translated speech.</p>
<p class="status">Gateway is running</p>
<div class="actions"><a class="button" href="/downloads/voicetranslate-extension.zip" download>Download Chrome extension</a><a class="button secondary" href="/guide/api">API Integration Guide</a><a class="button secondary" href="/guide/licensing">Licensing</a><a class="button secondary" href="#install">Installation</a></div>
<section id="install"><h2>Install the Chrome extension</h2><ol>
<li>Download the ZIP using the button above and extract it to any folder.</li>
<li>Open <code>chrome://extensions</code> in Chrome and enable Developer mode.</li>
<li>Select "Load unpacked" and choose the extracted folder.</li>
<li>Enter the access token supplied by your administrator, open a tab that is playing audio, and start captioning.</li>
</ol><p class="note">Chrome does not allow one-click installation directly from this site. Download, extract, and load the extension manually.</p></section>
<footer>Audio stays local · Whisper large-v3-turbo · VOICEVOX:ずんだもん · WebSocket /ws</footer></main></body></html>"""
    )


def read_guide_document(document_path: Path) -> str:
    """Read a configured guide as a bounded regular UTF-8 file."""
    descriptor = None
    try:
        descriptor = os.open(
            document_path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        file_status = os.fstat(descriptor)
        if (
            not stat.S_ISREG(file_status.st_mode)
            or file_status.st_size > MAX_GUIDE_DOCUMENT_BYTES
        ):
            raise FileNotFoundError
        with os.fdopen(descriptor, "rb") as document_file:
            descriptor = None
            contents = document_file.read(MAX_GUIDE_DOCUMENT_BYTES + 1)
        if len(contents) > MAX_GUIDE_DOCUMENT_BYTES:
            raise FileNotFoundError
        return contents.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FileNotFoundError from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def render_deployment_document(markdown: str, settings) -> str:
    """Replace the documented deployment tokens with validated public settings."""
    replacements = {
        "{{PUBLIC_BASE_URL}}": settings.public_origin,
        "{{PUBLIC_HOST}}": settings.public_host,
        "{{PUBLIC_WEBSOCKET_URL}}": settings.public_websocket_url,
        "{{ALLOWED_WEBSOCKET_ORIGIN}}": settings.resolved_allowed_websocket_origin,
    }
    for token, value in replacements.items():
        markdown = markdown.replace(token, value)
    if re.search(r"\{\{[A-Z][A-Z0-9_]*\}\}", markdown):
        raise ValueError("API guide contains an unknown deployment token")
    return markdown


@app.get("/guide/api")
def api_guide() -> HTMLResponse:
    try:
        markdown = read_guide_document(API_DOCUMENT_PATH)
        markdown = render_deployment_document(markdown, app.state.settings)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="API guide is unavailable") from exc

    return render_guide(markdown, title="API Integration Guide")


@app.get("/guide/licensing")
def licensing_guide() -> HTMLResponse:
    try:
        markdown = read_guide_document(LICENSING_DOCUMENT_PATH)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503, detail="Licensing guide is unavailable"
        ) from exc

    return render_guide(markdown, title="Licensing Guide")


def render_guide(markdown: str, *, title: str) -> HTMLResponse:
    """Render trusted Markdown text with raw HTML disabled."""

    rendered_document = MARKDOWN_RENDERER.render(markdown)
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · VoiceTranslate</title>
<style>
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:#0b1020;color:#eaf0ff;font-family:system-ui,sans-serif;line-height:1.72}}
header{{position:sticky;top:0;z-index:1;border-bottom:1px solid #273453;background:#0b1020e8;backdrop-filter:blur(12px)}}nav{{width:min(980px,calc(100% - 32px));margin:auto;padding:14px 0;display:flex;align-items:center;justify-content:space-between;gap:16px}}nav a{{color:#dce5ff;text-decoration:none;font-weight:700}}nav .home{{color:#77e3b3}}
article{{width:min(980px,calc(100% - 32px));margin:0 auto;padding:48px 0 96px}}h1{{font-size:clamp(2rem,6vw,3.5rem);line-height:1.12;letter-spacing:-.04em}}h2{{margin-top:2.4em;padding-top:.35em;border-top:1px solid #273453}}h3{{margin-top:2em}}a{{color:#8ecbff}}p,li{{color:#c8d2e9}}li+li{{margin-top:.35em}}
code{{border-radius:5px;background:#202c49;color:#e8eeff;padding:.14rem .4rem}}pre{{overflow:auto;border:1px solid #2d3b5d;border-radius:14px;background:#080d19;padding:18px}}pre code{{background:transparent;padding:0}}blockquote{{margin-left:0;border-left:4px solid #6d5dfc;padding-left:18px;color:#aebbd7}}
table{{display:block;max-width:100%;overflow-x:auto;border-collapse:collapse;margin:1.4em 0}}th,td{{border:1px solid #344363;padding:9px 12px;text-align:left;vertical-align:top}}th{{background:#18223b;color:#f5f7ff}}hr{{border:0;border-top:1px solid #273453}}
@media print{{header{{display:none}}body{{background:white;color:#111}}article{{width:100%;padding:0}}p,li{{color:#222}}pre{{white-space:pre-wrap}}}}
</style></head>
<body><header><nav><a class="home" href="/">VoiceTranslate</a><a href="/guide/api">API</a><a href="/guide/licensing">Licensing</a><a href="/downloads/voicetranslate-extension.zip">Chrome extension</a></nav></header>
<article>{rendered_document}</article></body></html>""",
        headers={"Cache-Control": "no-store"},
    )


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
MAX_EXTENSION_FILE_BYTES = 2 * 1024 * 1024
MAX_EXTENSION_ARCHIVE_INPUT_BYTES = 8 * 1024 * 1024


def extension_fingerprint(source_dir: Path) -> tuple[tuple[int, int, int, int], ...]:
    """Fingerprint fixed runtime files while rejecting links and oversized inputs."""
    fingerprint = []
    total_size = 0
    if source_dir.is_symlink():
        raise FileNotFoundError("extension source directory")

    for relative_name in REQUIRED_EXTENSION_FILES:
        current = source_dir
        for component in Path(relative_name).parts:
            current /= component
            if current.is_symlink():
                raise FileNotFoundError(relative_name)
        try:
            file_status = current.stat(follow_symlinks=False)
        except OSError as exc:
            raise FileNotFoundError(relative_name) from exc
        if (
            not stat.S_ISREG(file_status.st_mode)
            or file_status.st_size > MAX_EXTENSION_FILE_BYTES
        ):
            raise FileNotFoundError(relative_name)
        total_size += file_status.st_size
        fingerprint.append(
            (
                file_status.st_dev,
                file_status.st_ino,
                file_status.st_size,
                file_status.st_mtime_ns,
            )
        )

    if total_size > MAX_EXTENSION_ARCHIVE_INPUT_BYTES:
        raise FileNotFoundError("Chrome extension files exceed the size limit")
    return tuple(fingerprint)


def read_safe_extension_file(source_dir: Path, relative_name: str) -> bytes:
    """Read a bounded regular file without following symbolic links."""
    current = source_dir
    if current.is_symlink():
        raise FileNotFoundError(relative_name)
    for component in Path(relative_name).parts:
        current /= component
        if current.is_symlink():
            raise FileNotFoundError(relative_name)

    descriptor = None
    try:
        descriptor = os.open(
            current,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        file_status = os.fstat(descriptor)
        if (
            not stat.S_ISREG(file_status.st_mode)
            or file_status.st_size > MAX_EXTENSION_FILE_BYTES
        ):
            raise FileNotFoundError(relative_name)

        source_root = source_dir.resolve(strict=True)
        opened_path = Path(f"/proc/self/fd/{descriptor}").resolve(strict=True)
        if not opened_path.is_relative_to(source_root):
            raise FileNotFoundError(relative_name)

        with os.fdopen(descriptor, "rb") as extension_file:
            descriptor = None
            contents = extension_file.read(MAX_EXTENSION_FILE_BYTES + 1)
            if len(contents) > MAX_EXTENSION_FILE_BYTES:
                raise FileNotFoundError(relative_name)
            return contents
    except OSError as exc:
        raise FileNotFoundError(relative_name) from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def build_extension_archive(
    source_dir: Path,
    *,
    public_origin: str,
    public_websocket_url: str,
) -> bytes:
    """Build an unpacked Chrome extension archive with manifest.json at its root."""
    extension_files: dict[str, bytes] = {}
    try:
        for relative_name in REQUIRED_EXTENSION_FILES:
            extension_files[relative_name] = read_safe_extension_file(
                source_dir, relative_name
            )
    except FileNotFoundError as exc:
        unavailable_file = str(exc).strip("'")
        raise FileNotFoundError(
            f"Chrome extension file is unavailable: {unavailable_file}"
        ) from exc

    public_url = urlsplit(public_origin)
    websocket_url = urlsplit(public_websocket_url)
    if (
        public_url.scheme != "https"
        or websocket_url.scheme != "wss"
        or public_url.netloc != websocket_url.netloc
        or websocket_url.path != "/ws"
        or websocket_url.query
        or websocket_url.fragment
        or public_url.username
        or public_url.password
        or public_url.path not in {"", "/"}
        or public_url.query
        or public_url.fragment
        or websocket_url.username
        or websocket_url.password
    ):
        raise FileNotFoundError("Chrome extension endpoint configuration is invalid")

    try:
        manifest = json.loads(extension_files["manifest.json"])
        manifest.pop("host_permissions", None)
        manifest["content_security_policy"] = {
            "extension_pages": (
                "script-src 'self'; object-src 'self'; "
                f"connect-src {websocket_url.scheme}://{websocket_url.netloc}"
            )
        }
        extension_files["manifest.json"] = (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode()

        deployment_config = extension_files["shared/deployment-config.js"].decode()
        placeholder = '"__VOICETRANSLATE_WEBSOCKET_URL__"'
        if deployment_config.count(placeholder) != 1:
            raise ValueError
        extension_files["shared/deployment-config.js"] = deployment_config.replace(
            placeholder, json.dumps(public_websocket_url)
        ).encode()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError, TypeError) as exc:
        raise FileNotFoundError(
            "Chrome extension deployment template is invalid"
        ) from exc

    if sum(map(len, extension_files.values())) > MAX_EXTENSION_ARCHIVE_INPUT_BYTES:
        raise FileNotFoundError("Chrome extension files exceed the size limit")

    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for relative_name, contents in extension_files.items():
            archive_info = ZipInfo(relative_name, date_time=(1980, 1, 1, 0, 0, 0))
            archive_info.compress_type = ZIP_DEFLATED
            archive_info.external_attr = 0o100644 << 16
            archive.writestr(archive_info, contents, compresslevel=9)
    return output.getvalue()


@app.get("/downloads/voicetranslate-extension.zip")
async def download_extension() -> Response:
    try:
        settings = app.state.settings
        fingerprint = (
            extension_fingerprint(settings.extension_source_dir),
            settings.public_origin,
            settings.public_websocket_url,
        )
        if fingerprint != app.state.extension_archive_fingerprint:
            app.state.extension_archive = build_extension_archive(
                settings.extension_source_dir,
                public_origin=settings.public_origin,
                public_websocket_url=settings.public_websocket_url,
            )
            app.state.extension_archive_fingerprint = fingerprint
        archive = app.state.extension_archive
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="voicetranslate-extension.zip"',
            "Cache-Control": "no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    settings = websocket.app.state.settings
    if websocket.url.scheme != "wss" or not matches_public_authority(
        websocket.url, settings
    ):
        await websocket.close(code=1008, reason="Secure canonical endpoint is required")
        return
    slots = websocket.app.state.connection_slots
    if slots.locked():
        await websocket.close(code=1013, reason="Too many connections")
        return
    await slots.acquire()
    try:
        await _authenticated_websocket(websocket)
    finally:
        slots.release()


async def _authenticated_websocket(websocket: WebSocket) -> None:
    settings = websocket.app.state.settings
    origin = websocket.headers.get("origin")
    if not origin or not (
        origin == settings.resolved_allowed_websocket_origin
        or is_valid_chrome_extension_origin(origin)
    ):
        await websocket.close(code=1008, reason="Origin is not allowed")
        return
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(
            websocket.receive_text(), timeout=settings.start_timeout_seconds
        )
        start = StartMessage.model_validate_json(raw)
    except (ValidationError, json.JSONDecodeError) as exc:
        await websocket.send_json(
            {"type": "error", "stage": "start", "message": "Invalid start message"}
        )
        await websocket.close(code=1008, reason="Invalid start message")
        logging.getLogger(__name__).info("Rejected WebSocket start message: %s", exc)
        return
    except TimeoutError:
        await websocket.send_json(
            {"type": "error", "stage": "start", "message": "Start message timed out"}
        )
        await websocket.close(code=1008, reason="Start message timed out")
        return
    except WebSocketDisconnect:
        return

    if not secrets.compare_digest(
        start.access_token.get_secret_value(), websocket.app.state.access_token
    ):
        await websocket.send_json(
            {"type": "error", "stage": "authentication", "message": "Access denied"}
        )
        await websocket.close(code=1008, reason="Access denied")
        return

    slots = websocket.app.state.session_slots
    if slots.locked():
        await websocket.send_json(
            {"type": "error", "stage": "capacity", "message": "Another session is active"}
        )
        await websocket.close(code=1013, reason="Another session is active")
        return

    await slots.acquire()
    try:
        session = StreamingSession(
            websocket,
            start,
            settings,
            websocket.app.state.whisper,
            websocket.app.state.translator,
            websocket.app.state.voicevox,
        )
        try:
            await session.run()
        except WebSocketDisconnect:
            return
    finally:
        slots.release()


def is_valid_chrome_extension_origin(origin: str) -> bool:
    """Accept only canonical origins containing a valid Chrome extension ID."""
    try:
        parsed = urlsplit(origin)
        return (
            parsed.scheme == "chrome-extension"
            and re.fullmatch(r"[a-p]{32}", parsed.hostname or "") is not None
            and parsed.port is None
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and parsed.query == ""
            and parsed.fragment == ""
        )
    except ValueError:
        return False
