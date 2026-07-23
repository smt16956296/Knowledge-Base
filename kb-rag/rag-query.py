# -*- coding: utf-8 -*-
"""
KB RAG Query
============
Vector search over the knowledge base. Returns top-N relevant chunks.

Usage:
    py -3 rag-query.py "C++ 多线程死锁排查"
    py -3 rag-query.py "如何优化 CMake 构建速度" --top-k 3
    py -3 rag-query.py --interactive
    py -3 rag-query.py "xxx" --paths-only    # just file paths, no content
"""

import os
import sys
import argparse
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

import chromadb
from embed import ChineseEmbedding

CHROMA_PATH = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "kb-rag"
KB_PATH = r"D:\Github\Knowledge Base"


def search(query, top_k=5, paths_only=False):
    try:
        client = chromadb.PersistentClient(path=CHROMA_PATH)
        ef = ChineseEmbedding()
        collection = client.get_collection(
            name=COLLECTION_NAME, embedding_function=ef
        )
    except Exception as e:
        print(f"[Error] opening ChromaDB at {CHROMA_PATH}")
        print(f"   {e}")
        print("   Run rag-index.py first to build the index.")
        return

    results = collection.query(
        query_texts=[query],
        n_results=top_k,
    )

    ids = results.get("ids", [[]])[0]
    if not ids:
        print("  No results found.")
        return

    print(f"Top {len(ids)} results for: \"{query}\"\n")

    for i in range(len(ids)):
        meta = results["metadatas"][0][i]
        doc = results["documents"][0][i]
        dist = results.get("distances", [[None]])[0][i]

        file_path = meta.get("file", "?")
        heading = meta.get("heading", "")
        score = f"{1.0 - dist:.4f}" if dist is not None else "?"

        print(f"  [{i+1}] File: {file_path}")
        if heading:
            print(f"       Heading: {heading}")
        print(f"       Similarity: {score}")

        if not paths_only:
            preview = doc.strip()
            if len(preview) > 600:
                preview = preview[:600] + "..."
            print()
            for line in preview.split("\n"):
                print(f"       {line}")
        print()


def main():
    parser = argparse.ArgumentParser(description="KB RAG - vector search")
    parser.add_argument("query", nargs="?", help="Search query")
    parser.add_argument("--top-k", type=int, default=5, help="Results count (default: 5)")
    parser.add_argument("--paths-only", action="store_true", help="Show only file paths")
    parser.add_argument("-i", "--interactive", action="store_true", help="Interactive mode")

    args = parser.parse_args()

    if args.interactive or not args.query:
        print("=== KB RAG Query (Ctrl+C to exit) ===\n")
        try:
            while True:
                q = input("> ").strip()
                if q:
                    search(q, args.top_k, args.paths_only)
                    print("-" * 50)
        except KeyboardInterrupt:
            print("\nBye!")
        return

    search(args.query, args.top_k, args.paths_only)


if __name__ == "__main__":
    main()
