FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    NDR_DB_PATH=/data/ndr_rescue.db
WORKDIR /app
COPY requirements-deploy.txt .
RUN python -m pip install --no-cache-dir -r requirements-deploy.txt
COPY app ./app
RUN mkdir -p /data
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
