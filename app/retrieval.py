"""Chroma-backed retriever over the sample college FAQ."""
from __future__ import annotations

import json
import zlib
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from .config import settings
import re

STOP = set("a an the is are was were to of in on for and or with what how do does can i my me you your it this that be at by from when where which who will should would there their about if as not".split())

def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 2}

DATA = Path(__file__).parent / "data" / "faq.json"
HASH_DIM = 4096


@dataclass
class Doc:
    id: str
    title: str
    text: str
    similarity: float


def _hash_vec(text: str) -> list[float]:
    """Offline fallback embedding (bag-of-words hashing). No model download needed."""
    vec = [0.0] * HASH_DIM
    for w in words(text):  # lowercased content words (stopwords dropped)
        w = w[:-1] if len(w) > 3 and w.endswith("s") else w  # crude stemming: fees -> fee
        vec[zlib.crc32(w.encode()) % HASH_DIM] += 1.0
    norm = sum(v * v for v in vec) ** 0.5 or 1.0
    return [v / norm for v in vec]


class Embedder:
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self._ef = None
        if mode != "hash":
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            self._ef = DefaultEmbeddingFunction()  # ONNX MiniLM, downloaded once (~80MB)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._ef is None:
            return [_hash_vec(t) for t in texts]
        return [[float(x) for x in v] for v in self._ef(texts)]


class Retriever:
    def __init__(self) -> None:
        self.embedder = Embedder(settings.embeddings)
        client = chromadb.PersistentClient(path=settings.chroma_path,
                                           settings=ChromaSettings(anonymized_telemetry=False))
        self.col = client.get_or_create_collection(f"college_faq_{settings.embeddings}",
                                                   metadata={"hnsw:space": "cosine"}, embedding_function=None)
        faq = json.loads(DATA.read_text(encoding="utf-8"))
        self.col.upsert(ids=[d["id"] for d in faq], documents=[d["text"] for d in faq],
                        metadatas=[{"title": d["title"]} for d in faq],
                        embeddings=self.embedder.embed([f'{d["title"]}. {d["text"]}' for d in faq]))

    def count(self) -> int:
        return self.col.count()

    def search(self, query: str, k: int) -> list[Doc]:
        res = self.col.query(query_embeddings=self.embedder.embed([query]), n_results=k,
                             include=["documents", "distances", "metadatas"])
        return [Doc(i, m["title"], t, 1.0 - float(d)) for i, t, d, m in
                zip(res["ids"][0], res["documents"][0], res["distances"][0], res["metadatas"][0])]


_retriever: Retriever | None = None


def retriever() -> Retriever:
    global _retriever
    if _retriever is None:
        _retriever = Retriever()
    return _retriever
