from .module import PromptModule, run_sync


class EvaluateModule(PromptModule):
    module_type = "evaluate"

    async def async_evaluate(self, request_id: str, **kwargs):
        return await self.execute(request_id, **kwargs)

    def evaluate(self, request_id: str, **kwargs):
        return run_sync(self.async_evaluate(request_id, **kwargs))
