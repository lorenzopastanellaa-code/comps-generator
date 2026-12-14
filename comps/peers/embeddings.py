"""Business-description similarity: one vector per company, compared by cosine similarity.

Why: industry labels can mislead (Ferrari is filed under "Automobiles"; its business model is closer
to luxury houses). Every company in the universe has a short business description (financedatabase
``summary``). A sentence-embedding model turns each description into a vector so that companies that
*describe* similar businesses end up close together, whatever their label (D-051).

How it is used:
  * Built offline (weekly GitHub Action, or ``python -m comps.peers.embeddings build``) with
    sentence-transformers. The model is NOT needed at run time: the app only loads the vectors.
  * Stored as int8 (vectors are unit length, so x127 keeps ~2 decimal places of cosine), about 16 MB.
  * Published as a GitHub release asset so Streamlit Cloud can download it on first use.
  * Rebuilds are incremental: a description whose text hash is unchanged keeps its vector.

If the vectors are unavailable the peer screen still works, on classification and financials only,
and says so in its warnings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from comps.data.cache import PROJECT_ROOT

MODEL_NAME = "BAAI/bge-small-en-v1.5"     # 384 dimensions; best stage-1 recall of the two tested (D-051)
EMBEDDINGS_PATH = PROJECT_ROOT / "cache" / "embeddings.npz"
RELEASE_TAG = "data-embeddings"
RELEASE_URL = ("https://github.com/lorenzopastanellaa-code/comps-generator/releases/download/"
               f"{RELEASE_TAG}/embeddings.npz")
MAX_AGE = timedelta(days=30)               # re-download after this; the weekly build keeps it fresher
MIN_DESCRIPTION_CHARS = 40                 # shorter "descriptions" are usually just the company name
QUANT = 127.0                              # int8 scale for unit vectors


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


@dataclass
class DescriptionIndex:
    """Unit-length description vectors for a set of symbols."""

    symbols: np.ndarray            # str, one per row
    vectors: np.ndarray            # float32, (n, d), rows of unit length
    model: str
    built_at: str

    def __post_init__(self):
        self._row = {s: i for i, s in enumerate(self.symbols)}

    def __len__(self) -> int:
        return len(self.symbols)

    def has(self, symbol: str) -> bool:
        return symbol in self._row

    def similarities(self, symbol: str) -> pd.Series | None:
        """Cosine similarity of `symbol`'s description to every company's (1.0 = identical text)."""
        i = self._row.get(symbol)
        if i is None:
            return None
        return pd.Series(self.vectors @ self.vectors[i], index=self.symbols, copy=False)

    def similarity_to(self, symbol: str, others: list[str]) -> dict[str, float]:
        """Similarity of `symbol` to each of `others` (others without a description are left out)."""
        i = self._row.get(symbol)
        if i is None:
            return {}
        rows = [(o, self._row[o]) for o in others if o in self._row]
        if not rows:
            return {}
        sims = self.vectors[[r for _, r in rows]] @ self.vectors[i]
        return {o: float(s) for (o, _), s in zip(rows, sims)}

    # ---------------------------------------------------------------------------------- storage

    @classmethod
    def from_int8(cls, symbols, q: np.ndarray, model: str, built_at: str) -> "DescriptionIndex":
        v = q.astype(np.float32) / QUANT
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)   # undo rounding drift
        return cls(np.asarray(symbols).astype(str), v, model, built_at)

    @classmethod
    def load(cls, path: Path = EMBEDDINGS_PATH) -> "DescriptionIndex":
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["meta"]))
            return cls.from_int8(z["symbols"], z["vectors"], meta["model"], meta["built_at"])


def save(path: Path, symbols, q: np.ndarray, hashes, model: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = json.dumps({"model": model, "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "n": int(len(symbols)), "dim": int(q.shape[1])})
    tmp = path.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, symbols=np.asarray(symbols).astype(str), vectors=q.astype(np.int8),
                        hashes=np.asarray(hashes).astype(str), meta=np.array(meta))
    os.replace(tmp, path)


def quantize(v: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(v * QUANT), -127, 127).astype(np.int8)


# -------------------------------------------------------------------------------------- loading

def _download(url: str, path: Path, timeout: int = 60) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".download")
        with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:
            f.write(r.read())
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def load_descriptions(path: Path = EMBEDDINGS_PATH, url: str | None = RELEASE_URL,
                      max_age: timedelta = MAX_AGE) -> DescriptionIndex | None:
    """Local file if fresh, else download the published one; None if neither works."""
    fresh = path.exists() and (datetime.now(timezone.utc)
                               - datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)) < max_age
    if not fresh and url:
        _download(url, path)
    if not path.exists():
        return None
    try:
        return DescriptionIndex.load(path)
    except Exception:
        return None


# ------------------------------------------------------------------------------------- building

def descriptions_for(symbols) -> pd.Series:
    """Business descriptions (financedatabase `summary`) for the given universe symbols."""
    import financedatabase as fd

    s = fd.Equities().select()["summary"].reindex(pd.Index(symbols).astype(str))
    s = s[s.notna()].astype(str).str.strip()
    return s[s.str.len() >= MIN_DESCRIPTION_CHARS]


def build(path: Path = EMBEDDINGS_PATH, full: bool = False, model_name: str = MODEL_NAME,
          batch_size: int = 64) -> dict:
    """(Re)build the vectors for the current universe, reusing unchanged ones. Needs sentence-transformers."""
    from comps.peers.universe import load_universe

    texts = descriptions_for(load_universe().companies.index)
    hashes = texts.map(text_hash)

    old: dict[str, tuple[str, np.ndarray]] = {}
    if path.exists() and not full:
        with np.load(path, allow_pickle=False) as z:
            if json.loads(str(z["meta"]))["model"] == model_name:
                old = {s: (h, v) for s, h, v in zip(z["symbols"], z["hashes"], z["vectors"])}

    todo = [s for s in texts.index if s not in old or old[s][0] != hashes[s]]
    new_vecs: dict[str, np.ndarray] = {}
    if todo:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(model_name)
        enc = model.encode(texts[todo].tolist(), batch_size=batch_size, normalize_embeddings=True,
                           show_progress_bar=False, convert_to_numpy=True)
        new_vecs = dict(zip(todo, quantize(enc)))

    symbols = list(texts.index)
    q = np.stack([new_vecs[s] if s in new_vecs else old[s][1] for s in symbols])
    save(path, symbols, q, [hashes[s] for s in symbols], model_name)
    return {"companies": len(symbols), "embedded": len(todo), "reused": len(symbols) - len(todo)}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Build or fetch the business-description vectors.")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="embed descriptions (needs sentence-transformers)")
    b.add_argument("--full", action="store_true", help="re-embed everything, ignoring the existing file")
    sub.add_parser("download", help="fetch the published vectors")
    args = p.parse_args(argv)
    if args.cmd == "build":
        print(json.dumps(build(full=args.full)))
    else:
        ok = _download(RELEASE_URL, EMBEDDINGS_PATH)
        print("downloaded" if ok else "download failed")
        raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
