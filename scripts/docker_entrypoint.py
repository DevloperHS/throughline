"""Container entry point: build the built-in SQLite graph on first start, then serve.

1. Builds ``$THROUGHLINE_DATA_DIR/graph.sqlite`` from the committed extraction cache when it is
   missing (zero provider calls; prints how many articles were written and how long it took).
2. Starts uvicorn on ``0.0.0.0:$PORT`` (default 7860). No access log: request lines can carry
   query strings and the app logs nothing about visitors.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    data_dir = Path(os.environ.get("THROUGHLINE_DATA_DIR", "/data"))
    from throughline.hosting.bootstrap import build_builtin_graph

    info = build_builtin_graph(data_dir)
    print("graph:", json.dumps(info), flush=True)
    if info.get("provider_calls", 0):
        print("warning: the graph build made provider calls", flush=True)
    port = os.environ.get("PORT", "7860")
    os.execvp(
        "uvicorn",
        [
            "uvicorn",
            "throughline.api.app:app",
            "--host",
            "0.0.0.0",
            "--port",
            port,
            "--no-access-log",
        ],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
