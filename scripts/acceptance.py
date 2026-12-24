"""Read actual workspace file metadata for the isolated browser acceptance process."""

from pathlib import Path

from fastapi import Request

from pysurface import Contract, Service, source


class Document(Contract):
    id: str
    size: int


async def inventory(request: Request) -> list[Document]:
    return [
        Document(id=f.name, size=f.stat().st_size)
        for f in sorted(Path.cwd().iterdir())
        if f.is_file()
    ]


service = Service(sources=(source(Document, inventory),))
