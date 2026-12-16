import os
from typing import Any

import pdfplumber
from langchain_text_splitters import RecursiveCharacterTextSplitter

STORE_DIR = os.getenv("CHROMA_DIR", "store")
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
COLLECTION_NAME = "due_diligence"

splitter = RecursiveCharacterTextSplitter(chunk_size=900, chunk_overlap=120)
_collection = None


def norm(company: str) -> str:
    """Normalize company names for consistent storage/filtering."""
    return company.strip().lower()


def get_collection():
    """Lazily create/load a persistent Chroma collection."""
    global _collection
    if _collection is None:
        import chromadb
        from chromadb.utils import embedding_functions

        os.makedirs(STORE_DIR, exist_ok=True)
        ef = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)
        client = chromadb.PersistentClient(path=STORE_DIR)
        _collection = client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=ef,
        )
    return _collection


def _table_to_text(table: list[list[Any]]) -> str:
    rows = []
    for row in table or []:
        cells = [str(c or "").replace("\n", " ").strip() for c in row]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def ingest(path: str, company: str, doc_type: str, year: int) -> int:
    """Parse a PDF, chunk it, and upsert chunks into Chroma. Returns chunk count."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    col = get_collection()
    name = os.path.basename(path)
    key = norm(company)
    if not key:
        raise ValueError("Company name is required.")

    ids: list[str] = []
    docs: list[str] = []
    metas: list[dict[str, Any]] = []

    with pdfplumber.open(path) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""

            # Best-effort table extraction; table parsing can fail on some PDFs.
            try:
                for table in page.extract_tables() or []:
                    table_text = _table_to_text(table)
                    if table_text:
                        text += "\n" + table_text
            except Exception:
                pass

            text = text.strip()
            if not text:
                continue

            for i, chunk in enumerate(splitter.split_text(text)):
                chunk = chunk.strip()
                if not chunk:
                    continue
                ids.append(f"{key}-{name}-{page_num}-{i}")
                docs.append(chunk)
                metas.append(
                    {
                        "source": f"{name} p.{page_num}",
                        "company": key,
                        "doc_type": doc_type,
                        "year": int(year),
                        "file_name": name,
                        "page": page_num,
                    }
                )

    # Upsert in batches to avoid oversized requests.
    for start in range(0, len(ids), 128):
        end = start + 128
        col.upsert(ids=ids[start:end], documents=docs[start:end], metadatas=metas[start:end])

    return len(ids)
