FROM python:3.12-slim
WORKDIR /app
COPY . /app
ENV ODS_DB_PATH=/data/ods_defenders.sqlite3
EXPOSE 8080
CMD ["sh", "-c", "python server.py --host 0.0.0.0 --port ${PORT:-8080}"]
