import os
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
MAX_API_BODY = 64 * 1024
MAX_DOCUMENT_BODY = 2 * 1024 * 1024
DOCUMENT_UPLOAD_PATH = "/api/v1/policy-document-imports"


def demo_password_enabled() -> bool:
    return os.getenv("OPSPILOT_DEMO", "false").casefold() == "true"


def browser_origin() -> str | None:
    configured = os.getenv("OPSPILOT_PUBLIC_ORIGIN", "")
    demo = demo_password_enabled()
    if not configured and demo:
        configured = f"http://127.0.0.1:{os.getenv('OPSPILOT_WEB_PORT', '5177')}"
    try:
        url = urlsplit(configured)
        if not url.hostname or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
            return None
        if url.scheme != "https" and not (demo and url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost")):
            return None
        port = url.port
        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        suffix = f":{port}" if port and port != (443 if url.scheme == "https" else 80) else ""
        return f"{url.scheme}://{host}{suffix}"
    except ValueError:
        return None


def require_browser_origin(request: Request):
    allowed = browser_origin()
    if allowed is None or request.headers.getlist("Origin") != [allowed]:
        raise HTTPException(403, {"code": "BROWSER_ORIGIN_DENIED", "message": "Use the OpsPilot workspace for this action."})


def browser_session_cookie() -> str:
    return "__Host-opspilot_session" if (browser_origin() or "").startswith("https://") else "opspilot_session"


def set_browser_session(response: Response, token: str):
    name = browser_session_cookie()
    response.set_cookie(name, token, max_age=8 * 60 * 60, httponly=True, secure=name.startswith("__Host-"),
                        samesite="strict", path="/")


def clear_browser_session(response: Response):
    name = browser_session_cookie()
    response.delete_cookie(name, httponly=True, secure=name.startswith("__Host-"), samesite="strict", path="/")


def size_error(status: int) -> dict[str, str]:
    if status == 400:
        return {"code": "INVALID_CONTENT_LENGTH", "message": "The request size could not be verified."}
    return {"code": "REQUEST_TOO_LARGE", "message": "The request exceeds the permitted size."}


class RequestSizeLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or scope["method"] in SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        limit = MAX_DOCUMENT_BODY if scope["path"].rstrip("/") == DOCUMENT_UPLOAD_PATH else MAX_API_BODY
        lengths = Headers(scope=scope).getlist("content-length")
        status = 0
        if lengths:
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                status = 400
            elif len(lengths[0]) > 12 or int(lengths[0]) > limit:
                status = 413
        if status:
            response = JSONResponse({"detail": size_error(status)}, status_code=status)
            await response(scope, receive, send)
            return

        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, size_error(413))
            return message

        await self.app(scope, bounded_receive, send)
