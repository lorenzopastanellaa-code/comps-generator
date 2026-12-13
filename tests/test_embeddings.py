"""Business-description vectors: storage round trip, similarity, graceful absence (offline)."""

import numpy as np
import pytest

from comps.peers import embeddings as E


def unit(rows):
    v = np.array(rows, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def test_quantize_round_trip_keeps_cosine(tmp_path):
    rng = np.random.default_rng(0)
    v = unit(rng.normal(size=(50, 384)))
    path = tmp_path / "e.npz"
    E.save(path, [f"S{i}" for i in range(50)], E.quantize(v), ["h"] * 50, "test-model")
    idx = E.DescriptionIndex.load(path)
    assert len(idx) == 50 and idx.model == "test-model"
    exact = v @ v[0]
    approx = idx.similarities("S0").to_numpy()
    assert np.abs(exact - approx).max() < 0.01            # int8 storage costs < 0.01 of cosine
    assert idx.similarities("S0")["S0"] == pytest.approx(1.0, abs=1e-3)


def test_similarity_lookups():
    idx = E.DescriptionIndex(np.array(["A", "B", "C"]), unit([[1, 0], [1, 1], [0, 1]]), "m", "t")
    assert idx.has("A") and not idx.has("Z")
    assert idx.similarities("Z") is None
    s = idx.similarity_to("A", ["B", "C", "Z"])
    assert set(s) == {"B", "C"}                            # no description -> left out
    assert s["B"] == pytest.approx(np.sqrt(0.5)) and s["C"] == pytest.approx(0.0, abs=1e-6)
    assert idx.similarity_to("Z", ["A"]) == {}


def test_missing_file_and_failed_download_give_none(tmp_path):
    assert E.load_descriptions(tmp_path / "none.npz", url=None) is None
    assert E.load_descriptions(tmp_path / "none.npz", url="http://127.0.0.1:9/nothing.npz") is None


def test_corrupt_file_gives_none(tmp_path):
    p = tmp_path / "bad.npz"
    p.write_bytes(b"not a zip")
    assert E.load_descriptions(p, url=None) is None


def test_text_hash_is_stable():
    assert E.text_hash("Ferrari designs luxury sports cars") == E.text_hash("Ferrari designs luxury sports cars")
    assert E.text_hash("a") != E.text_hash("b")
