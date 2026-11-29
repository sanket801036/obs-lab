# One image definition for all 12 Python services. Build context is ./services
# so the shared obslib can be copied in; SERVICE picks which app to run.
FROM python:3.11-slim

# Troubleshooting tools are installed on purpose: the whole point of this lab
# is to practise `top`, `ps`, `ss`, `iostat`, `df` and `curl` *inside* a
# container the way you would on a real box.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl procps iproute2 net-tools lsof sysstat vim-tiny less ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY _shared/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY _shared/obslib /app/obslib

ARG SERVICE
COPY ${SERVICE}/ /app/
ENV SERVICE_NAME=${SERVICE} SERVICE_VERSION=1.0.0 PORT=8000 UVICORN_WORKERS=1

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

# One worker by default, and that is a deliberate choice, not laziness.
#
# With a single worker, a request that blocks the event loop also blocks
# /health -- which is how the oversized-payload incident in this lab escalates
# from "a slow screen" to "the watchdog restarted the service". That cascade is
# worth seeing happen.
#
# Set UVICORN_WORKERS=2 (or more) on a service to watch the same fault stop
# causing restarts: a second worker answers /health while the first is busy
# serialising 50MB. It is a mitigation, not a fix -- the fix is pagination --
# but it is exactly the trade-off you argue about at 2am.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT} --workers ${UVICORN_WORKERS}"]
