# Image du pipeline de collecte. À construire depuis la racine du dépôt :
#   docker build -f data_pipeline/Dockerfile -t urban-mobility-pipeline .

# Python 3.11 : le pilote Cassandra y dispose du module asyncore.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1

WORKDIR /app

# Dépendances d'abord : la couche reste en cache tant que la liste ne change pas.
COPY data_pipeline/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Le pipeline utilise les clients des API publiques du dossier starter.
COPY data_pipeline ./data_pipeline
COPY starter ./starter

# Le service ne s'exécute pas avec le compte root.
RUN useradd --system --uid 10001 --no-create-home appuser
USER 10001

# Collecte en continu, toutes les COLLECT_INTERVAL_SECONDS.
CMD ["python", "-m", "data_pipeline.run"]
