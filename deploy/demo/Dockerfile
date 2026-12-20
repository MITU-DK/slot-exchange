FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY dist dist
COPY app app
COPY round.json .
ENV PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
EXPOSE 7860
CMD ["python","-m","uvicorn","app.server:app","--host","0.0.0.0","--port","7860","--no-access-log","--limit-concurrency","64"]
