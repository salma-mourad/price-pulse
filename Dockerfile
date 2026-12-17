FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
# Le conteneur charge les collectes dans PostgreSQL, entraîne le modèle, puis lance l'API
CMD ["sh", "-c", "python run_pipeline.py && python train_model.py && uvicorn pricepulse.api.app:app --host 0.0.0.0 --port 8000"]
