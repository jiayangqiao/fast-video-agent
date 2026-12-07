"""FastAPI transport adapter for independently testable application hooks."""
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from .module import call_hook


class OpenRequest(BaseModel):
    model_config = ConfigDict(extra="allow")


class HttpInterface:
    def __init__(self, method: str = "POST", is_log: bool = True):
        self.method = method.upper()
        if self.method not in {"GET", "POST"}:
            raise ValueError("HttpInterface supports GET and POST.")
        self.is_log = is_log
        self.path = "/chat"
        self.module_name = type(self).__name__
        self.chat_application = None
        self._mounted = False

    def define_request_format(self) -> type[BaseModel]:
        return OpenRequest

    def get_request_id(self, req: dict) -> str:
        return str(req.get("request_id") or uuid4().hex)

    def gen_request(self, request_id: str, req: dict) -> dict:
        return req

    def process_inference_results(self, request_id: str, req: dict, inference_results: Any) -> Any:
        return inference_results

    def execution_fail_response(self, request_id: str, error_message: str) -> Any:
        return JSONResponse(status_code=500, content={"error": "inference_failed", "request_id": request_id})

    async def handle_request(self, request_id: str, req: dict):
        inputs = await call_hook(self.gen_request, request_id=request_id, req=req)
        if not isinstance(inputs, dict):
            raise TypeError("gen_request() must return a dictionary.")
        result = await self.chat_application.dispatch(request_id, inputs)
        return await call_hook(self.process_inference_results, request_id=request_id, req=req, inference_results=result)

    async def _handle(self, req: dict):
        request_id = uuid4().hex
        try:
            request_id = str(await call_hook(self.get_request_id, req=req))
            return await self.handle_request(request_id, req)
        except Exception as error:
            if self.is_log:
                self.chat_application.logger.write(request_id=request_id, module_name=self.module_name,
                                                   method="http", status="failed", error_type=type(error).__name__)
            return await call_hook(self.execution_fail_response, request_id=request_id,
                                   error_message=f"{type(error).__name__}: inference failed")

    async def mount(self, app: FastAPI) -> None:
        if self._mounted:
            return
        request_format = await call_hook(self.define_request_format)
        if not isinstance(request_format, type) or not issubclass(request_format, BaseModel):
            raise TypeError("define_request_format() must return a Pydantic model class.")
        if self.method == "POST":
            async def endpoint(req: request_format):
                return await self._handle(req.model_dump())
        else:
            async def endpoint(request: Request):
                try:
                    req = request_format.model_validate(dict(request.query_params))
                except ValidationError as error:
                    errors = [{**item, "loc": ("query", *item["loc"])} for item in error.errors()]
                    raise RequestValidationError(errors) from error
                return await self._handle(req.model_dump())
        app.add_api_route(self.path, endpoint, methods=[self.method], name=self.module_name)
        self._mounted = True
