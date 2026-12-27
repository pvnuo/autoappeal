FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data OMP_THREAD_LIMIT=1
WORKDIR /app
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng fonts-dejavu-core ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home --home-dir /data desk && mkdir -p /data
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY bot.py appeal.py storage.py tracking.py documents.py start.py ./
COPY browser/ ./browser/
RUN tesseract --list-langs | grep -Fx eng && python -c "import bot, documents, tracking"
CMD ["python", "start.py"]
