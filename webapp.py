"""One-page review: upload a Python file, list the vulnerabilities.

    python -m uvicorn webapp:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from harness import review_file

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 100_000

app = FastAPI(title="Vulnerability review")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "web" / "index.html")


@app.post("/scan")
async def scan(file: UploadFile = File(...), model: bool = True) -> dict:
    name = file.filename or ""
    if not name.endswith(".py"):
        raise HTTPException(status_code=400, detail="Upload a .py file.")
    raw = await file.read()
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="File is larger than 100 KB.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="File is not UTF-8 text.") from exc
    with TemporaryDirectory() as directory:
        path = Path(directory) / "upload.py"
        path.write_text(text, encoding="utf-8", newline="\n")
        review = review_file(path, use_model=model)
    return {
        "findings": [
            {
                "vulnerability": finding.vulnerability,
                "name": finding.name,
                "line_numbers": list(finding.line_numbers),
            }
            for finding in review.findings
        ],
        "model_error": review.model_error,
    }
