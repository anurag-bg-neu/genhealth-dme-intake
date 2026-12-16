from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.validators import ISSUE_MESSAGES, Issue


class FieldValidationError(Exception):
    """Order fields failed `app.validators`. Rendered as a 422 listing every issue."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("Order fields failed validation")
        self.issues = issues


def _code(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase.lower().replace(" ", "_").replace("-", "_")
    except ValueError:
        return "error"


def install_error_handlers(app: FastAPI) -> None:
    """Every error body is `{code, detail}`. Error bodies never echo request input."""

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            {"code": _code(exc.status_code), "detail": exc.detail},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse({"code": "validation_error", "detail": errors}, status_code=422)

    @app.exception_handler(FieldValidationError)
    async def field_validation_error(_: Request, exc: FieldValidationError) -> JSONResponse:
        errors = [
            {"loc": ["body", i.field], "msg": ISSUE_MESSAGES[i.code], "code": str(i.code)}
            for i in exc.issues
        ]
        return JSONResponse({"code": "validation_error", "detail": errors}, status_code=422)
