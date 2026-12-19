"""RAG: potong dokumen docs/*.md per subjudul (##), embed, simpan & cari di ChromaDB.

Jalankan `uv run python rag.py` sekali untuk membangun index (dan setiap kali dokumen berubah).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import chromadb
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).parent
DOCS_DIR = ROOT / "docs"
CHROMA_DIR = ROOT / "data" / "chroma"
COLLECTION = "astronomi"
# Model multibahasa karena dokumen & pertanyaan berbahasa Indonesia (~220 MB, diunduh sekali).
EMBED_MODEL = os.getenv("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
# Jarak cosine di atas ini dianggap tidak relevan -> RAG bilang "tidak ditemukan".
MAX_DISTANCE = float(os.getenv("RAG_MAX_DISTANCE", "0.75"))


@lru_cache
def _embedder():
    from fastembed import TextEmbedding

    return TextEmbedding(EMBED_MODEL)


def _embed(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _embedder().embed(texts)]


def _collection():
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_or_create_collection(COLLECTION, embedding_function=None, metadata={"hnsw:space": "cosine"})


def chunk_markdown(path: Path) -> list[dict]:
    """Satu chunk = satu bagian '## Subjudul' beserta isinya."""
    title, chunks, current = path.stem, [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            current = {"source": path.name, "title": title, "section": line[3:].strip(), "lines": [], "ref": ""}
            chunks.append(current)
        elif current is not None and line.startswith("Referensi:"):
            # Rujukan disimpan sebagai metadata, tidak ikut di-embed agar tidak mengganggu pencarian.
            current["ref"] = line[len("Referensi:"):].strip()
        elif current is not None and line.strip():
            current["lines"].append(line.strip())
    return [
        {
            "source": c["source"],
            "section": c["section"],
            "reference": c["ref"],
            "text": f"{c['title']} - {c['section']}\n" + " ".join(c["lines"]),
        }
        for c in chunks
        if c["lines"]
    ]


def build_index() -> int:
    chunks = [c for p in sorted(DOCS_DIR.glob("*.md")) for c in chunk_markdown(p)]
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    if COLLECTION in [c.name for c in client.list_collections()]:
        client.delete_collection(COLLECTION)
    col = _collection()
    col.add(
        ids=[f"{c['source']}#{i}" for i, c in enumerate(chunks)],
        documents=[c["text"] for c in chunks],
        metadatas=[{"source": c["source"], "section": c["section"], "reference": c["reference"]} for c in chunks],
        embeddings=_embed([c["text"] for c in chunks]),
    )
    return len(chunks)


def search_docs(query: str, k: int = 3) -> dict:
    """Cari k potongan dokumen paling relevan. Mengembalikan sumber (file + subjudul) tiap potongan."""
    col = _collection()
    if col.count() == 0:
        return {"error": "Index dokumen kosong. Jalankan dulu: uv run python rag.py"}
    res = col.query(query_embeddings=_embed([query]), n_results=min(k, col.count()))
    hits = [
        {"source": m["source"], "section": m["section"], "reference": m.get("reference", ""), "distance": round(d, 3), "text": doc}
        for doc, m, d in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])
        if d <= MAX_DISTANCE
    ]
    if not hits:
        return {"results": [], "message": "Tidak ada dokumen yang relevan dengan pertanyaan ini."}
    return {"results": hits}


if __name__ == "__main__":
    print(f"Index dibangun: {build_index()} potongan dokumen di {CHROMA_DIR}")
