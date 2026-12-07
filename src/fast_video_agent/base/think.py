from .module import PromptModule, run_sync


class ThinkModule(PromptModule):
    module_type = "think"

    async def async_think(self, request_id: str, **kwargs):
        return await self.execute(request_id, **kwargs)

    def think(self, request_id: str, **kwargs):
        return run_sync(self.async_think(request_id, **kwargs))
