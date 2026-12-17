FROM python:3.12-slim

WORKDIR /app

COPY server.py ./
COPY platforms/ platforms/
COPY static/ static/

RUN useradd -m -u 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 8420

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8420/api/config', timeout=4).status == 200 else 1)"

CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "8420"]