# Image du tableau de bord. À construire depuis la racine du dépôt :
#   docker build -f frontend/Dockerfile -t urban-mobility-dashboard .

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

WORKDIR /app

# Dépendances d'abord : la couche reste en cache tant que la liste ne change pas.
COPY frontend/requirements-python.txt .
RUN pip install --no-cache-dir -r requirements-python.txt

# Le dashboard ne dépend que de son code : les données viennent de l'API.
COPY frontend ./frontend

# Le service ne s'exécute pas avec le compte root.
RUN useradd --system --uid 10001 --no-create-home appuser
USER 10001

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=8)"]

CMD ["streamlit", "run", "frontend/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--browser.gatherUsageStats=false"]
