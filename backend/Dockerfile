# Image de l'API. À construire depuis la racine du dépôt :
#   docker build -f backend/Dockerfile -t urban-mobility-api .

# Python 3.11 : le pilote Cassandra y dispose du module asyncore.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dépendances d'abord : la couche reste en cache tant que la liste ne change pas.
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# L'API réutilise les connexions définies dans data_pipeline.
COPY backend ./backend
COPY data_pipeline ./data_pipeline

# Le service ne s'exécute pas avec le compte root.
RUN useradd --system --uid 10001 --no-create-home appuser
USER 10001

EXPOSE 8000

# /api/health échoue (503) lorsque PostgreSQL est indisponible.
HEALTHCHECK --interval=30s --timeout=15s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=12)"]

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
