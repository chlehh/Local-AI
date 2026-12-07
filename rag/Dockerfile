# Image de l'API RAG (FastAPI) : page web, API /ask et API compatible OpenAI pour Open WebUI.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api.py ingest.py index.html ./
COPY docs ./docs
RUN useradd -r -u 10001 rag && chown -R rag /app
USER rag
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=10s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8001/health')"
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8001"]
