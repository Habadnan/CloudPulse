FROM python:3.14-slim
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --create-home cloudpulse
COPY backend/app.py backend/models.py backend/registry.py /app/backend/
COPY cloudpulse/status.py cloudpulse/credentials.py /app/cloudpulse/
COPY dashboard/storage.py dashboard/index.html /app/dashboard/
RUN mkdir -p /data /config && chown cloudpulse:cloudpulse /data /config
USER cloudpulse
ENV CLOUDPULSE_DB=/data/cloudpulse.sqlite3
EXPOSE 3000
CMD ["python", "-m", "uvicorn", "backend.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "3000"]
