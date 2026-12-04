# Image du pipeline ETL (collecte périodique Dott + Open-Meteo)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY common/ common/
COPY starter/ starter/
COPY data_pipeline/ data_pipeline/

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8001
CMD ["python", "-m", "data_pipeline.run"]
