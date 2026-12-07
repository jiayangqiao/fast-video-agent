"""Artifact storage ports. A local copy is never advertised as remote BlobStore."""

import asyncio
import os
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field


class StoredArtifact(BaseModel):
    key: str
    url: str
    metadata: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class ArtifactStorage(Protocol):
    async def mirror(self, source_url: str, *, key: str | None = None) -> StoredArtifact: ...


class LocalArtifactStorage:
    """Stream a real file to local storage, optionally served by the host application."""

    provider_compatible = False

    def __init__(
        self,
        root: str | Path,
        public_base_url: str | None = None,
        *,
        max_bytes: int = 2 * 1024**3,
        client: httpx.AsyncClient | None = None,
    ):
        self.root = Path(root).expanduser().resolve()
        self.public_base_url = public_base_url.rstrip("/") if public_base_url else None
        self.max_bytes = max_bytes
        self.client = client

    async def mirror(self, source_url: str, *, key: str | None = None) -> StoredArtifact:
        parsed = urlsplit(source_url)
        if parsed.scheme == "demo":
            raise ValueError("模拟地址不包含可下载媒体")
        key = key or uuid4().hex + Path(parsed.path).suffix
        destination = (self.root / key).resolve()
        if not destination.is_relative_to(self.root) or destination == self.root:
            raise ValueError("存储key不能越过artifact根目录")
        await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + f".{uuid4().hex}.part")
        total = 0
        try:
            with temporary.open("wb") as output:
                if parsed.scheme in {"http", "https"}:
                    own_client = self.client is None
                    client = self.client or httpx.AsyncClient(timeout=120, follow_redirects=True)
                    try:
                        async with client.stream("GET", source_url) as response:
                            response.raise_for_status()
                            async for chunk in response.aiter_bytes(1024 * 1024):
                                total += len(chunk)
                                if total > self.max_bytes:
                                    raise ValueError("媒体超过配置的下载大小上限")
                                await asyncio.to_thread(output.write, chunk)
                    finally:
                        if own_client:
                            await client.aclose()
                elif parsed.scheme in {"", "file"}:
                    source = (
                        Path(unquote(parsed.path) if parsed.scheme else source_url)
                        .expanduser()
                        .resolve()
                    )
                    with source.open("rb") as incoming:
                        while chunk := await asyncio.to_thread(incoming.read, 1024 * 1024):
                            total += len(chunk)
                            if total > self.max_bytes:
                                raise ValueError("媒体超过配置的下载大小上限")
                            await asyncio.to_thread(output.write, chunk)
                else:
                    raise ValueError("仅支持本地文件和HTTP(S)媒体")
                await asyncio.to_thread(output.flush)
            await asyncio.to_thread(os.replace, temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        normalized = destination.relative_to(self.root).as_posix()
        url = (
            f"{self.public_base_url}/{quote(normalized, safe='/')}"
            if self.public_base_url
            else destination.as_uri()
        )
        return StoredArtifact(key=normalized, url=url, metadata={"storage": "local", "size": total})

    async def aclose(self):
        """Injected HTTP clients remain owned by their caller."""
