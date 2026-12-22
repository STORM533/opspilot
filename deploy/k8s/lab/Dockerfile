FROM ghcr.io/astral-sh/uv:0.13.7 AS uv
FROM python:3.12-slim
WORKDIR /lab
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
COPY scripts/fault_lab.py deploy/k8s/lab/exporter.py ./
USER 10001:10001
CMD [".venv/bin/python", "exporter.py"]
