FROM ghcr.io/astral-sh/uv:0.10.7 AS uv
FROM hashicorp/terraform:1.17.2 AS terraform
FROM python:3.12-slim-bookworm

COPY --from=uv /uv /usr/local/bin/uv
COPY --from=terraform /bin/terraform /usr/local/bin/terraform
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git gosu openssh-client \
    && rm -rf /var/lib/apt/lists/*

ARG MGMT_UID=1000
ARG MGMT_GID=1000
RUN groupadd --gid "${MGMT_GID}" albatross \
    && useradd --uid "${MGMT_UID}" --gid "${MGMT_GID}" --create-home albatross

WORKDIR /srv/mgmt
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH=/srv/mgmt/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group ops --no-install-project
COPY app/ ./app/
COPY deploy/ /opt/albatross/image-deploy/
RUN install -m 0755 /opt/albatross/image-deploy/entrypoint.sh /usr/local/bin/albatross-entrypoint
USER albatross
ENTRYPOINT ["/usr/local/bin/albatross-entrypoint"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
