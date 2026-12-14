FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /srv/margulan/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend/pyproject.toml backend/uv.lock ./
RUN python -m pip install --no-cache-dir uv==0.13.15 \
    && uv sync --locked --no-dev --python /usr/local/bin/python
ENV PATH="/srv/margulan/backend/.venv/bin:$PATH"
COPY backend/app/ app/
COPY backend/migrations/ migrations/
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
