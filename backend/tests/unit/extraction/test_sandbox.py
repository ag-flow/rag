from __future__ import annotations

import asyncio
import json

import pytest

from rag.extraction import errors as err
from rag.extraction.contract import SourceFile
from rag.extraction.sandbox import ExtractionLimits, run_isolated
from tests.extraction_samples.hostile import SAMPLE_MODULE, HostileConfig

LIMITS = ExtractionLimits(timeout_seconds=30, memory_bytes=1024**3)


async def _run(behaviour: str, limits: ExtractionLimits = LIMITS) -> str:
    source = SourceFile(name="x.docx", extension=".docx", content=behaviour.encode())
    document = await run_isolated(SAMPLE_MODULE, source, HostileConfig(), limits)
    return document.sections[0].content


async def test_library_prints_do_not_corrupt_the_result() -> None:
    assert await _run("print") == "propre"


async def test_child_receives_no_service_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAG_MASTER_KEY", "secret-du-service")
    environment = json.loads(await _run("environment"))
    assert "PYTHONPATH" in environment
    assert "secret-du-service" not in environment.values()


@pytest.mark.parametrize(
    ("behaviour", "expected"),
    [
        ("memory", err.ExtractionResourceLimitError),
        ("crash", err.ExtractionResourceLimitError),
        ("flood", err.ExtractedTextTooLargeError),
        ("refuse", err.FileInvalidError),
        ("write", err.ExtractionFailedError),
    ],
)
async def test_misbehaviour_becomes_a_typed_error(
    behaviour: str, expected: type[err.ExtractionError]
) -> None:
    with pytest.raises(expected):
        await _run(behaviour)


async def test_unexpected_error_does_not_leak_document_content() -> None:
    with pytest.raises(err.ExtractionFailedError) as caught:
        await _run("leak")
    assert "confidentiel" not in str(caught.value)


@pytest.mark.parametrize("behaviour", ["sleep", "spin"])
async def test_endless_extraction_is_killed(behaviour: str) -> None:
    limits = ExtractionLimits(timeout_seconds=2, memory_bytes=1024**3)
    async with asyncio.timeout(10):
        with pytest.raises((err.ExtractionTimeoutError, err.ExtractionResourceLimitError)):
            await _run(behaviour, limits)


async def test_cancellation_kills_the_child(monkeypatch: pytest.MonkeyPatch) -> None:
    started: asyncio.Queue[asyncio.subprocess.Process] = asyncio.Queue()
    create = asyncio.create_subprocess_exec

    async def _spy(*args: object, **kwargs: object) -> asyncio.subprocess.Process:
        process = await create(*args, **kwargs)  # type: ignore[arg-type]
        started.put_nowait(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _spy)
    task = asyncio.create_task(_run("sleep"))
    child = await started.get()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert child.returncode is not None
