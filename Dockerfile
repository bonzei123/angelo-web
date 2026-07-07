FROM python:3.11-slim

# System-Zertifikate vorab aktualisieren, um SSL-Fehler bei externen Requests zu minimieren
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    nodejs \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Layer-Caching für Abhängigkeiten ausnutzen
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Der Container läuft intern immer auf Port 5000
EXPOSE 5000

# Uvicorn als nativer ASGI-Server für FastAPI
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "4"]