from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.config import Settings, protect_logs
from backend.contracts import START, TURN, StartRequest, StartResponse, TurnRequest, TurnResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    protect_logs()
    settings = settings or Settings()
    app = FastAPI(title="RescueDesk", redirect_slashes=False)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # FastAPI's default validation detail can echo an entire credential-bearing body.
        return JSONResponse({"detail": "invalid_request"}, status_code=422)

    if settings.enable_eval_api:

        @app.post(START, response_model=StartResponse)
        def start(body: StartRequest) -> StartResponse:
            raise HTTPException(501, "conversation_engine_unavailable")

        @app.post(TURN, response_model=TurnResponse)
        def turn(id: str, body: TurnRequest) -> TurnResponse:
            raise HTTPException(501, "conversation_engine_unavailable")

    return app
