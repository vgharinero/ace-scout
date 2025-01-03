FROM python:3.11-slim
RUN apt-get update && apt-get install -y at && \
	rm -rf /var/lib/apt/lists/*
CMD service atd start && tail -f /dev/null
WORKDIR /app
COPY app/ /app
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY crontab /etc/cron.d/crawl-tournaments
RUN chmod 0644 /etc/cron.d/crawl-tournaments && \
	crontab /etc/cron.d/crawl-tournaments
RUN chmod +x /app/main.py
CMD ["cron", "-f"]
