"""HTTP routes. Routes only: every result comes from `app.pipeline`."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import pipeline
from app.models import Presets, Stack, StackLayout

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; "
    "script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)

app = FastAPI(
    title="GaN LED stack visualizer",
    description="Lay out GaN LED material stacks for presentation diagrams.",
    version="0.1.0",
)


def _describe(error: dict) -> str:
    """One readable sentence for a validation error, e.g. 'Layer 3 from the bottom: ...'."""
    loc = [part for part in error.get("loc", ()) if part != "body"]
    where = ""
    if len(loc) >= 2 and loc[0] == "layers" and isinstance(loc[1], int):
        where = f"Layer {loc[1] + 1} from the bottom"
        fields = [str(p) for p in loc[3:] if not isinstance(p, int)]  # loc[2] is the layer kind
        if fields:
            where += f", {'.'.join(fields)}"
    elif loc:
        where = ".".join(str(p) for p in loc)
    message = str(error.get("msg", "invalid value")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Report the first invalid input as one plain message the page can show."""
    errors = exc.errors()
    detail = _describe(errors[0]) if errors else "invalid request"
    if len(errors) > 1:
        detail += f" (and {len(errors) - 1} more problem{'s' if len(errors) > 2 else ''})"
    return JSONResponse(status_code=422, content={"detail": detail})


@app.middleware("http")
async def security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Add a content security policy and basic hardening headers to every response."""
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/api/presets")
def get_presets() -> Presets:
    """Material menus and the default stack the page starts with."""
    return pipeline.presets()


@app.post("/api/stack/layout")
def post_layout(stack: Stack) -> StackLayout:
    """Lay out a stack (listed bottom first) for drawing, with labels and total thicknesses."""
    return pipeline.layout_stack(stack)


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
