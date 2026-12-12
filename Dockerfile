FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && groupadd -r -g 10001 app && useradd -r -u 10001 -g 10001 -d /app app \
 && mkdir -p /srv/static /srv/media && chown app:app /srv/static /srv/media
COPY . .
USER app
