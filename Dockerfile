FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 calendar && mkdir -p /data && chown calendar /data
COPY app.py calendar_export.py ./
COPY templates templates
COPY static static
USER calendar
CMD ["gunicorn","--bind","0.0.0.0:8000","--timeout","120","--workers","2","app:app"]
