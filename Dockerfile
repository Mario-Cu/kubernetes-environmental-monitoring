FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --disable-pip-version-check .

ENV PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "-m", "envmon.ingestor"]
