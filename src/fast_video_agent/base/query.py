"""Replaceable retrieval module with an honest local keyword-search default."""
import asyncio
import inspect
import re
import time
from typing import Any

from .module import call_hook, run_sync


class QueryModule:
    module_type = "query"

    def __init__(self, records: list[dict] | None = None, retriever=None):
        self.records = records or []
        self.retriever = retriever
        self.module_name = type(self).__name__
        self.logger = None

    async def async_query(self, request_id: str, query_content: str, query_field: str = "text",
                          top_k: int = 5, result_fields: list[str] | None = None,
                          min_score: float | None = None, **kwargs) -> Any:
        started, status, result, error_type = time.perf_counter(), "success", None, None
        try:
            result = await self._query(request_id, query_content, query_field, top_k,
                                       result_fields, min_score, **kwargs)
            return result
        except BaseException as error:
            status = "failed"
            error_type = type(error).__name__
            raise
        finally:
            if self.logger:
                self.logger.write(request_id=request_id, module_name=self.module_name,
                                  module_type=self.module_type, method="async_query", status=status, error_type=error_type,
                                  duration_ms=round((time.perf_counter() - started) * 1000, 3),
                                  inputs={"query_content": query_content}, result=result)

    async def _query(self, request_id: str, query_content: str, query_field: str,
                     top_k: int, result_fields: list[str] | None,
                     min_score: float | None, **kwargs) -> Any:
        if top_k < 1:
            raise ValueError("top_k must be positive.")
        if self.retriever:
            inputs = dict(request_id=request_id, query_content=query_content, query_field=query_field,
                          top_k=top_k, result_fields=result_fields, min_score=min_score, **kwargs)
            if inspect.iscoroutinefunction(self.retriever):
                results = await self.retriever(**inputs)
            else:
                results = await asyncio.to_thread(self.retriever, **inputs)
        else:
            tokens = set(re.findall(r"\w+", query_content.casefold()))
            results = []
            for record in self.records:
                text = str(record.get(query_field, "")).casefold()
                score = sum(token in text for token in tokens) / max(len(tokens), 1)
                if score <= 0 or min_score is not None and score < min_score:
                    continue
                item = {key: record[key] for key in result_fields if key in record} if result_fields else dict(record)
                results.append({**item, "score": score})
            results = sorted(results, key=lambda item: item["score"], reverse=True)[:top_k]
        return await call_hook(self.process_query_results, request_id=request_id,
                               query_content=query_content, query_results=results)

    def query(self, request_id: str, **kwargs):
        return run_sync(self.async_query(request_id, **kwargs))

    def process_query_results(self, query_results: Any, **kwargs) -> Any:
        return query_results
