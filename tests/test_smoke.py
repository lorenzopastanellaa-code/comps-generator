"""Phase 0 smoke test: project skeleton imports and dependencies are installed."""

import importlib

import pytest

MODULES = [
    "comps",
    "comps.data.fetch",
    "comps.data.fx",
    "comps.peers.universe",
    "comps.peers.select",
    "comps.calc.multiples",
    "comps.output.excel",
]

DEPENDENCIES = ["pandas", "pyarrow", "yfinance", "financedatabase", "openpyxl", "streamlit"]


@pytest.mark.parametrize("name", MODULES)
def test_project_module_imports(name):
    importlib.import_module(name)


@pytest.mark.parametrize("name", DEPENDENCIES)
def test_dependency_installed(name):
    importlib.import_module(name)
