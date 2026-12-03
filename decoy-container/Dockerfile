FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Fixed non-root uid (the shared ghost volume is chowned to it by init-perms in docker-compose.yml).
RUN adduser -D -H -u 10002 -s /sbin/nologin decoy

WORKDIR /app
COPY decoy_server.py ghost_admin.py ./
COPY seed/ ./seed/

USER 10002
EXPOSE 8000

CMD ["python", "decoy_server.py"]
