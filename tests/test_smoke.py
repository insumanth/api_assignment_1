"""Phase 0 smoke test: the package and key dependencies import on this Python."""

import importlib

import pytest

MODULES = [
    "hotel_dataops",
    "hotel_dataops.pipeline",
    "hotel_dataops.flows",
    "hotel_dataops.api",
    "prefect",
    "pandas",
    "numpy",
    "sklearn",
    "scipy",
    "matplotlib",
    "seaborn",
    "fastapi",
    "httpx",
    "docx",
]


@pytest.mark.parametrize("name", MODULES)
def test_imports(name: str) -> None:
    importlib.import_module(name)
