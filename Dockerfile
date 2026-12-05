FROM node:22-bookworm-slim AS frontend
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
COPY shared/ /build/shared/
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN groupadd --gid 10001 nightframe \
    && useradd --no-create-home --uid 10001 --gid nightframe nightframe \
    && mkdir /data /app/media \
    && chown nightframe:nightframe /data
COPY app.py ./
COPY backend/ backend/
COPY frontend/ frontend/
COPY admin/ admin/
COPY --from=frontend /build/web/dist/ web/dist/
USER 10001:10001
EXPOSE 8000
CMD ["python", "app.py", "--data", "/data", "--media", "/app/media", "--empty", "serve", "--production"]
