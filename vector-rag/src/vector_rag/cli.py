import argparse

from .config import settings
from .ingest import ingest
from .retrieve import query


def main() -> None:
    parser = argparse.ArgumentParser(prog="vector-rag")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("ingest", help="Rasterize the corpus and index it in Qdrant.")

    query_parser = sub.add_parser("query", help="Retrieve the top-k matching pages.")
    query_parser.add_argument("text")
    query_parser.add_argument("-k", "--top-k", type=int, default=5)
    query_parser.add_argument("--doc", action="append", help="Restrict to these doc ids.")

    serve_parser = sub.add_parser("serve", help="Serve /search for the benchmark gateway.")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8766)

    args = parser.parse_args()

    if args.command == "ingest":
        n = ingest(settings)
        print(f"Indexed {n} pages into '{settings.qdrant_collection}'.")

    elif args.command == "query":
        results = query(settings, args.text, args.top_k, args.doc)
        for r in results:
            print(f"{r.score:.4f}  {r.doc_id} p{r.page_num}  {r.image_path}")

    elif args.command == "serve":
        from .server import serve

        serve(settings, args.host, args.port)
