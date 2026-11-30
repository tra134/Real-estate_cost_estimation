# MLflow tracking server with the Postgres driver (the stock image does not ship one).
FROM python:3.12.8-slim

RUN pip install --no-cache-dir "mlflow==3.4.0" "psycopg2-binary==2.9.10"

RUN useradd --create-home --uid 1000 mlflow && mkdir -p /mlartifacts && chown mlflow /mlartifacts
USER mlflow
EXPOSE 5000
