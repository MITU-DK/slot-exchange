FROM python:3.12-slim-bookworm AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY alembic.ini .
COPY backend/app backend/app
COPY examples/round.json examples/round.json
COPY backend/migrations backend/migrations
USER 10001:10001
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--no-access-log", "--host", "0.0.0.0", "--port", "8000"]

FROM api AS integration
USER root
COPY backend/requirements-test.txt backend/
RUN pip install --no-cache-dir -r backend/requirements-test.txt
COPY backend/conftest.py backend/
COPY backend/integration backend/integration
COPY examples/campus_client.py examples/campus_client.py
COPY examples/seed_demo.py examples/seed_demo.py
USER 10001:10001
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q", "--capture=tee-sys", "backend/integration"]

FROM node:24-bookworm-slim AS build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY examples/round.json /app/examples/round.json
COPY frontend/ ./
RUN npm run build

FROM nginx:stable-alpine AS web
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend/dist /usr/share/nginx/html
