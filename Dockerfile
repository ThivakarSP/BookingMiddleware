# Stage 1: Build Customer & Admin Vite/React SPAs
FROM node:20-alpine AS frontend-builder

WORKDIR /build/customer
COPY apps/customer/package.json ./
RUN npm install --no-audit --no-fund
COPY apps/customer/ ./
RUN npm run build

WORKDIR /build/admin
COPY apps/admin/package.json ./
RUN npm install --no-audit --no-fund
COPY apps/admin/ ./
RUN npm run build

# Stage 2: Python API & Worker runtime
FROM python:3.11-slim
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir -e ".[postgres,dev]"

COPY config/ ./config/
COPY alembic.ini ./
COPY --from=frontend-builder /build/customer/dist ./apps/customer/dist
COPY --from=frontend-builder /build/admin/dist ./apps/admin/dist

CMD ["uvicorn", "src.gateway.api:app", "--host", "0.0.0.0", "--port", "8000"]
