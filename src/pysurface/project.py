"""Manage the one JSON document shared by the authoring tool and runtime."""

import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from .api import Service
from .base import Contract
from .components import Definition
from .schema import Manifest


class Snapshot(Contract):
    """A checked document and the content revision expected on the next save."""

    filename: str
    revision: str
    manifest: Manifest


class Changed(Exception):
    """Another writer changed this file after the editor loaded it."""


@dataclass(frozen=True, slots=True)
class Project:
    """Local authoring target. All cooperating writers lock the same sibling file."""

    path: Path
    service: Service

    def initialize(self) -> Snapshot:
        """Open an existing document or create an empty page at a new path."""
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self._lock():
            if self.path.exists():
                return self.read()
            return self._write(Definition.empty(self.path.stem))

    def _lock(self) -> FileLock:
        return FileLock(self.path.with_name("." + self.path.name + ".lock"), timeout=5)

    def read(self) -> Snapshot:
        """Read one consistent set of bytes. Reject invalid external edits."""
        return self._snapshot(self.path.read_bytes())

    def _snapshot(self, data: bytes) -> Snapshot:
        return Snapshot(
            filename=self.path.name,
            revision=sha256(data).hexdigest(),
            manifest=self.service.compile(data),
        )

    def save(self, definition: Definition, revision: str) -> Snapshot:
        """Validate before replacement. Stale saves never overwrite the current file."""
        with self._lock():
            if not self.path.exists() or sha256(self.path.read_bytes()).hexdigest() != revision:
                raise Changed
            return self._write(definition)

    def _write(self, definition: Definition) -> Snapshot:
        checked = self.service.compile(definition).app
        data = (
            checked.model_dump_json(indent=2, exclude_none=True, warnings="error") + "\n"
        ).encode()
        # Validate the exact persisted bytes through the same path as a future read.
        snapshot = self._snapshot(data)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
            stage = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(stage, self.path)
            finally:
                stage.unlink(missing_ok=True)
        return snapshot
