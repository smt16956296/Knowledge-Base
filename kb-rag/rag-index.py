"""
KB RAG Indexer
==============
Scans Obsidian knowledge base, chunks .md files by headings,
and indexes into ChromaDB with ONNX-based embeddings.

Usage:
    py -3 rag-index.py [--rebuild]
"""

import os
import re
import hashlib
import sys
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

import chromadb
from embed import ChineseEmbedding

KB_PATH = r"D:\Github\Knowledge Base"
CHROMA_PATH = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "kb-rag"

SKIP_DIRS = {".obsidian", ".trash", "attachments", "kb-rag", "__pycache__"}


def strip_frontmatter(text):
    """Remove YAML frontmatter if present."""
    if text.startswith("---"):
        m = re.match(r'^---\s*.*?\n---\s*\n', text, re.DOTALL)
        if m:
            return text[m.end():]
    return text


def chunk_markdown(text, filepath):
    """
    Split markdown into chunks by ## or ### headings.
    Each chunk inherits the nearest parent heading chain for context.
    """
    chunks = []
    lines = text.split("\n")

    h1 = None   # # Title (usually page title)
    h2 = None   # ## Section
    h3 = None   # ### Subsection
    current_lines = []

    heading_re = re.compile(r'^(#{1,6})\s+(.+)$')

    def flush():
        if not current_lines:
            return
        body = "\n".join(current_lines).strip()
        if not body:
            return
        chain = " > ".join(filter(None, [h1, h2, h3]))
        chunks.append({
            "text": body,
            "heading": chain,
            "file": filepath,
        })

    for line in lines:
        m = heading_re.match(line)
        if m:
            flush()
            level = len(m.group(1))
            text = m.group(2).strip()
            if level == 1:
                h1 = text
                h2 = None
                h3 = None
            elif level == 2:
                h2 = text
                h3 = None
                current_lines = [line]
                continue
            elif level == 3:
                h3 = text
                current_lines = [line]
                continue
            else:
                pass  # deeper headings, keep as part of content
        current_lines.append(line)

    flush()
    return chunks


def get_all_md_files():
    """Recursively collect all .md files, skipping excluded dirs."""
    files = []
    for root, dirs, names in os.walk(KB_PATH):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            if n.endswith(".md"):
                files.append(os.path.join(root, n))
    return files


def main():
    rebuild = "--rebuild" in sys.argv

    print("=" * 55)
    print("  KB RAG Indexer")
    print("=" * 55)
    print(f"  KB:   {KB_PATH}")
    print(f"  DB:   {CHROMA_PATH}")

    md_files = get_all_md_files()
    print(f"\n  Found {len(md_files)} .md files\n")

    # Init ChromaDB
    print("  Initialising ChromaDB (first run downloads ONNX model ~80 MB)...")
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    ef = ChineseEmbedding()

    if rebuild:
        try:
            client.delete_collection(COLLECTION_NAME)
            print("  Existing collection deleted (--rebuild).")
        except Exception:
            pass

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
    )

    # Check existing count
    existing_count = collection.count()
    if existing_count > 0 and not rebuild:
        print(f"\n  Collection already has {existing_count} chunks.")
        print("  Pass --rebuild to re-index from scratch.\n")
        return

    # Index
    all_chunks = []
    for fp in md_files:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception as e:
            print(f"  [!] Cannot read {fp}: {e}")
            continue

        body = strip_frontmatter(raw)
        rel = os.path.relpath(fp, KB_PATH)
        all_chunks.extend(chunk_markdown(body, rel))

    print(f"  Generated {len(all_chunks)} chunks\n  Writing to DB...")

    BATCH = 100
    for i in range(0, len(all_chunks), BATCH):
        batch = all_chunks[i : i + BATCH]
        ids, docs, metas = [], [], []
        for j, c in enumerate(batch):
            uid = hashlib.md5(
                f"{c['file']}|{c['heading']}|{j}".encode()
            ).hexdigest()[:12]
            ids.append(f"{uid}")
            docs.append(c["text"])
            metas.append({
                "file": c["file"],
                "heading": c["heading"][:200],
            })
        collection.add(ids=ids, documents=docs, metadatas=metas)

    print(f"\n  [OK] Done! Indexed {len(all_chunks)} chunks.")
    print(f"  Collection: '{COLLECTION_NAME}'  |  Entries: {collection.count()}")


if __name__ == "__main__":
    main()
