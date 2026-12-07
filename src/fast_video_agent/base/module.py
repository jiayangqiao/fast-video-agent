"""Explicit module execution, provider injection and multimodal prompts."""
import asyncio
import base64
import inspect
import re
import time
from typing import Any

from .types.model import ModelProvider


async def call_hook(function, **kwargs):
    """Allow compact hooks without forcing every lifecycle argument on subclasses."""
    signature = inspect.signature(function)
    if not any(p.kind == p.VAR_KEYWORD for p in signature.parameters.values()):
        kwargs = {key: value for key, value in kwargs.items() if key in signature.parameters}
    result = function(**kwargs)
    return await result if inspect.isawaitable(result) else result


def run_sync(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    coroutine.close()
    raise RuntimeError("Use the async_* method with await inside an existing event loop.")


class PromptModule:
    module_type = "module"

    def __init__(self, model: ModelProvider | None = None, prompt: str | None = None,
                 timeout: float = 60, **model_options: Any):
        if timeout <= 0:
            raise ValueError("Module timeout must be positive.")
        self.model = model
        self.prompt = prompt
        self.timeout = timeout
        self.model_options = model_options
        self.module_name = type(self).__name__
        self.logger = None
        self._ready = False

    def initialize_prompt(self) -> str:
        return self.prompt if self.prompt is not None else "{input}"

    async def setup(self, model: ModelProvider | None = None, **kwargs) -> None:
        self.model = self.model or model
        if self.model is None:
            raise ValueError(f"Module {self.module_name} requires a model provider.")
        self.prompt = await call_hook(self.initialize_prompt)
        if not isinstance(self.prompt, str):
            raise TypeError("initialize_prompt() must return a string.")
        self._ready = True

    @staticmethod
    def _image(value: Any) -> dict:
        if isinstance(value, bytes):
            value = "data:image/png;base64," + base64.b64encode(value).decode("ascii")
        if isinstance(value, dict):
            if "base64" in value:
                value = f"data:{value.get('media_type', 'image/png')};base64,{value['base64']}"
            elif "url" in value:
                value = value["url"]
        if not isinstance(value, str) or not value.startswith(("http://", "https://", "data:image/")):
            raise ValueError("Image placeholders require an HTTP(S) URL, image data URL, bytes or a base64/media_type object.")
        return {"type": "image_url", "image_url": {"url": value}}

    def render_messages(self, **inputs: Any) -> list[dict]:
        prompt = self.prompt if self.prompt is not None else self.initialize_prompt()
        content, offset = [], 0
        try:
            for match in re.finditer(r"(?<!\{)\{([a-zA-Z_]\w*):image\}(?!\})", prompt):
                text = prompt[offset:match.start()].format_map(inputs)
                if text:
                    content.append({"type": "text", "text": text})
                content.append(self._image(inputs[match.group(1)]))
                offset = match.end()
            text = prompt[offset:].format_map(inputs)
        except KeyError as error:
            raise ValueError(f"Missing prompt input: {error.args[0]}") from error
        if not content:
            return [{"role": "user", "content": text}]
        if text:
            content.append({"type": "text", "text": text})
        return [{"role": "user", "content": content}]

    def process_inference_results(self, request_id: str, inference_results: Any, **kwargs) -> Any:
        return inference_results

    async def execute(self, request_id: str, **inputs: Any) -> Any:
        if not self._ready:
            await self.setup()
        started = time.perf_counter()
        status, error_type = "success", None
        result = None
        try:
            async with asyncio.timeout(self.timeout):
                response = await self.model.complete(self.render_messages(**inputs),
                                                     **{**self.model_options, "request_id": request_id})
                result = await call_hook(self.process_inference_results, request_id=request_id,
                                         inference_results=response.content, model_response=response)
                return result
        except BaseException as error:
            status = "failed"
            error_type = type(error).__name__
            raise
        finally:
            if self.logger:
                self.logger.write(request_id=request_id, module_name=self.module_name,
                                  module_type=self.module_type, method="execute", status=status, error_type=error_type,
                                  duration_ms=round((time.perf_counter() - started) * 1000, 3),
                                  inputs=inputs, result=result)

    async def stream(self, request_id: str, **inputs: Any):
        if not self._ready:
            await self.setup()
        async with asyncio.timeout(self.timeout):
            async for response in self.model.stream(self.render_messages(**inputs),
                                                     **{**self.model_options, "request_id": request_id}):
                yield response
