FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
# Editable install keeps the code in /app, where alembic and uvicorn run from.
RUN pip install --no-cache-dir -e . \
    && useradd --create-home libcheck \
    && mkdir /data && chown libcheck /data
USER libcheck
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000"]
