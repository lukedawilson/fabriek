FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    git nodejs npm coreutils ca-certificates curl && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
CMD ["sleep", "infinity"]
