# Divine AI Studio — Production Container (FastAPI + FFmpeg + Node/Remotion)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7861 \
    HOST=0.0.0.0 \
    HEADLESS=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    nodejs \
    npm \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements-docker.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements-docker.txt

COPY remotion/package*.json ./remotion/
RUN cd remotion && npm ci --omit=dev

COPY . .

RUN mkdir -p Raw Export work/jobs work/projects assets/voice_models

EXPOSE 7861

CMD ["python", "app/server.py"]
