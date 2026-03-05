FROM python:3.11-slim

WORKDIR /app

COPY app /app/app
COPY web /app/web
COPY defaults /app/defaults
COPY data /app/data
COPY runtime /app/runtime

EXPOSE 8080

CMD ["python", "-m", "app.server"]
