"""Local vector store: fastembed embeddings + numpy cosine top-k, persisted to index/.

No paid embedding API and no heavy vector DB — brute-force cosine over normalized vectors is
plenty fast for a campaign-scale corpus (thousands of chunks). fastembed is imported lazily so
the rest of the bot still loads if the knowledge deps aren't installed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_MODEL = "BAAI/bge-small-en-v1.5"  # ~130 MB, downloaded once on first use; 384-dim
_DIM = 384


@dataclass
class Chunk:
    text: str
    source: str  # asset file the chunk came from (relative path)


class KnowledgeStore:
    def __init__(self, index_dir: Path) -> None:
        self._dir = index_dir
        self._vecs_path = index_dir / "vectors.npy"
        self._meta_path = index_dir / "chunks.jsonl"
        self._embedder = None
        self._vecs: np.ndarray | None = None
        self._chunks: list[Chunk] = []

    # --- embedding ---------------------------------------------------------
    def _embed(self, texts: list[str]) -> np.ndarray:
        if self._embedder is None:
            from fastembed import TextEmbedding  # lazy: heavy import, optional dep

            self._embedder = TextEmbedding(model_name=_MODEL)
        arr = np.array(list(self._embedder.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        return arr / np.clip(norms, 1e-8, None)  # normalize so dot == cosine

    # --- build / persist ---------------------------------------------------
    def build(self, chunks: list[Chunk]) -> None:
        self._chunks = chunks
        self._vecs = (
            self._embed([c.text for c in chunks])
            if chunks
            else np.zeros((0, _DIM), dtype=np.float32)
        )
        self._dir.mkdir(parents=True, exist_ok=True)
        np.save(self._vecs_path, self._vecs)
        with self._meta_path.open("w", encoding="utf-8") as f:
            for c in chunks:
                f.write(json.dumps({"text": c.text, "source": c.source}, ensure_ascii=False) + "\n")

    def load(self) -> bool:
        if not (self._vecs_path.exists() and self._meta_path.exists()):
            return False
        self._vecs = np.load(self._vecs_path)
        self._chunks = [
            Chunk(text=d["text"], source=d["source"])
            for d in (json.loads(line) for line in self._meta_path.read_text("utf-8").splitlines() if line.strip())
        ]
        return True

    # --- query -------------------------------------------------------------
    def retrieve(self, query: str, k: int = 4) -> list[Chunk]:
        if self._vecs is None and not self.load():
            return []
        if self._vecs is None or len(self._chunks) == 0:
            return []
        q = self._embed([query])[0]
        sims = self._vecs @ q
        top = np.argsort(-sims)[:k]
        return [self._chunks[i] for i in top]

    def __len__(self) -> int:
        if self._vecs is None:
            self.load()
        return len(self._chunks)
