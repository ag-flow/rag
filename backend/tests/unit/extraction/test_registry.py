from __future__ import annotations

import pytest

from rag.extraction.contract import SourceFile, validate_params
from rag.extraction.errors import ExtractorNotInstalledError, ExtractorUnavailableError
from rag.extraction.registry import BUILTIN_MODULES, ExtractorRegistry, load_registry
from tests.extraction_samples.slides import SAMPLE_MODULE, SlidesExtractor

SAMPLES = "tests.extraction_samples"


def test_load_registry_exposes_manifest_and_working_extractor() -> None:
    registry = load_registry([f"{SAMPLES}.slides"])
    assert [(m.slug, m.version) for m in registry.manifests()] == [("slides", "1.2.0")]
    extractor = registry.get("slides")
    document = extractor.extract(
        SourceFile(name="deck.pptx", extension=".pptx", content=b"un\ndeux"),
        validate_params(extractor.manifest, {}),
    )
    assert [s.content for s in document.sections] == ["un", "deux"]


@pytest.mark.parametrize(
    ("module", "reason"),
    [
        ("broken_import", "ImportError"),
        ("not_an_extractor", "TypeError"),
        ("slides_twin", "ValueError"),
        ("missing", "ModuleNotFoundError"),
    ],
)
def test_load_registry_faulty_module_is_declared_and_others_survive(
    module: str, reason: str
) -> None:
    registry = load_registry([f"{SAMPLES}.slides", f"{SAMPLES}.{module}"])
    assert [m.slug for m in registry.manifests()] == ["slides"]
    assert [(u.module, u.reason) for u in registry.unavailable] == [(f"{SAMPLES}.{module}", reason)]


def test_get_unknown_slug_raises_not_installed() -> None:
    with pytest.raises(ExtractorNotInstalledError):
        ExtractorRegistry({}).get("slides")


def test_check_health_failure_hides_parser_details() -> None:
    extractor = SlidesExtractor()
    extractor.failure = RuntimeError("/usr/lib/libparser.so introuvable")
    with pytest.raises(ExtractorUnavailableError) as caught:
        ExtractorRegistry({SAMPLE_MODULE: extractor}).check_health("slides")
    assert "libparser" not in str(caught.value)


def test_builtin_modules_all_load() -> None:
    registry = load_registry()
    assert registry.unavailable == ()
    assert len(registry.manifests()) == len(BUILTIN_MODULES)


def test_builtin_modules_stay_inside_the_shipped_package() -> None:
    assert all(m.startswith("rag.extraction.plugins.") for m in BUILTIN_MODULES)
