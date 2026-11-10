FROM python:3.14-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements-cloud.txt /app/backend/
RUN pip install --no-cache-dir -r backend/requirements-cloud.txt && useradd --create-home cloudpulse
COPY backend/app.py backend/models.py backend/registry.py backend/settings.py backend/firestore.py backend/serve.py /app/backend/
COPY cloudpulse/status.py cloudpulse/credentials.py /app/cloudpulse/
COPY dashboard/storage.py dashboard/index.html /app/dashboard/
RUN mkdir -p /data /config && chown cloudpulse:cloudpulse /data /config
USER cloudpulse
ENV CLOUDPULSE_DB=/data/cloudpulse.sqlite3
EXPOSE 3000
CMD ["python", "-B", "-m", "backend.serve"]
