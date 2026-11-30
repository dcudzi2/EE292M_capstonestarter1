"""HTTP routes. Routes only: every result comes from `app.pipeline`."""

import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import pipeline
from app.models import IVCurve, Presets, Stack, StackLayout

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
# Frontend libraries are installed into the image at build time (see docker/Dockerfile).
VENDOR_DIR = Path(os.environ.get("VENDOR_DIR", "/opt/vendor"))

# Plotly injects its own <style> elements, hence 'unsafe-inline' for styles only.
# Scripts and connections stay limited to this app.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)

app = FastAPI(
    title="Capstone - GaN LEDs",
    description="Lay out GaN LED material stacks and plot I-V curves from CSV exports.",
    version="0.2.0",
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


@app.exception_handler(pipeline.IVFileError)
async def iv_file_error(_request: Request, exc: pipeline.IVFileError) -> JSONResponse:
    """Report an unreadable upload as one plain message."""
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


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
    if not request.url.path.startswith("/api/"):
        # Page files: revalidate every time (cheap 304s) so an updated page is never stale.
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/presets")
def get_presets() -> Presets:
    """Material menus and the default stack the page starts with."""
    return pipeline.presets()


@app.post("/api/stack/layout")
def post_layout(stack: Stack) -> StackLayout:
    """Lay out a stack (listed bottom first) for drawing, with labels and total thicknesses."""
    return pipeline.layout_stack(stack)


@app.post("/api/iv/curve", responses={413: {"description": "File larger than 10 MB"}})
async def post_iv_curve(
    file: UploadFile,
    smooth: Annotated[
        bool, Form(description="Use the 5-point Savitzky-Golay dI/dV (default true).")
    ] = True,
    fit_min: Annotated[
        float | None, Form(allow_inf_nan=False, description="Lower limit of the linear fit, V.")
    ] = None,
    fit_max: Annotated[
        float | None, Form(allow_inf_nan=False, description="Upper limit of the linear fit, V.")
    ] = None,
    ideality_min_v: Annotated[
        float,
        Form(allow_inf_nan=False, description="Ideality factor starts at this voltage, V."),
    ] = pipeline.IDEALITY_MIN_VOLTAGE_DEFAULT,
    temperature_c: Annotated[
        float | None,
        Form(allow_inf_nan=False, description="Temperature for n in °C (or give temperature_k)."),
    ] = None,
    temperature_k: Annotated[
        float | None,
        Form(allow_inf_nan=False, description="Temperature for n in K (default 295.15 K)."),
    ] = None,
) -> IVCurve:
    """Read V1 (V) and I1 (A) from an uploaded B1500A .csv, with dI/dV and V_T.

    Given a fit region, a line is fitted there and V_T is its x-intercept.
    Nothing is kept.
    """
    if (fit_min is None) != (fit_max is None):
        raise HTTPException(422, "Give both fit_min and fit_max, or neither.")
    if fit_min is not None and fit_max is not None and fit_min >= fit_max:
        raise HTTPException(422, "The lower fit limit must be below the upper fit limit.")
    fit_range = (fit_min, fit_max) if fit_min is not None and fit_max is not None else None
    kelvin = pipeline.resolve_temperature_k(celsius=temperature_c, kelvin=temperature_k)
    try:
        content = await file.read(pipeline.MAX_CSV_BYTES + 1)
    finally:
        await file.close()
    return pipeline.iv_curve(
        file.filename or "", content, smooth, fit_range, ideality_min_v, kelvin
    )


app.mount("/vendor", StaticFiles(directory=VENDOR_DIR, check_dir=False), name="vendor")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
