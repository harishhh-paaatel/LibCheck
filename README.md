# LibCheck

Library management system: FastAPI + SQLite + plain JavaScript. **Work in progress** (phase 1 of 11 done).
The full README (architecture, ER diagram, screenshots, design decisions) is written in the final phase.

## Developer quick start (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\activate
cd backend
pip install -e ".[dev]"
alembic upgrade head
uvicorn --factory app.main:create_app --reload
# open http://127.0.0.1:8000/docs
```

Run checks:

```powershell
ruff check . ; ruff format --check . ; pytest --cov=app
```
