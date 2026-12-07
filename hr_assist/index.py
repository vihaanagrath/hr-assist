"""RAG step 4: turn every chunk into a vector and store it.

Run once (or whenever a policy changes):   python -m hr_assist.index
"""
import json
import shutil

from . import config
from .ingest import load_all_chunks

_embedder = None


def get_embedder():
    """The embedding model runs on this computer. Nothing is sent to an outside service."""
    global _embedder
    if _embedder is None:
        from fastembed import TextEmbedding
        _embedder = TextEmbedding(model_name=config.EMBED_MODEL)
    return _embedder


def get_collection(create: bool = False):
    import chromadb
    client = chromadb.PersistentClient(path=str(config.chroma_dir()))
    if create:
        return client.create_collection("hr_policies", metadata={"hnsw:space": "cosine"})
    return client.get_collection("hr_policies")


def build_index() -> dict:
    config.DATA_DIR.mkdir(exist_ok=True)
    if config.chroma_dir().exists():        # only a build that never finished, or a manual rebuild from the command line
        shutil.rmtree(config.chroma_dir())

    chunks = load_all_chunks()
    # Small batches keep memory low: one big batch of long sections needs several GB, which a free host does not have.
    vectors = [v.tolist() for v in get_embedder().embed([c.search_text for c in chunks], batch_size=8)]

    collection = get_collection(create=True)
    collection.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=vectors,
        documents=[c.search_text for c in chunks],
        metadatas=[{"doc_no": c.doc_no, "doc_title": c.doc_title, "version": c.version,
                    "status": c.status, "is_fixture": c.is_fixture, "section_no": c.section_no}
                   for c in chunks],
    )
    config.chunks_file().write_text(json.dumps([c.to_dict() for c in chunks], ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    words = [len(c.text.split()) for c in chunks]
    return {"chunks": len(chunks), "kb_chunks": sum(not c.is_fixture for c in chunks),
            "fixture_chunks": sum(c.is_fixture for c in chunks),
            "documents": len({c.doc_no for c in chunks if not c.is_fixture}),
            "avg_words": round(sum(words) / len(words)), "max_words": max(words),
            "dimensions": len(vectors[0]), "embedding_model": config.EMBED_MODEL}


if __name__ == "__main__":
    print(json.dumps(build_index(), indent=2))
