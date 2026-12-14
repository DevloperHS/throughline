from fastapi import FastAPI

from throughline import __version__

app = FastAPI(title="Throughline", version=__version__)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
