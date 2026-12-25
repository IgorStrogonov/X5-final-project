FROM python:3.12.12-slim-bookworm AS build
WORKDIR /build
RUN python -m venv /opt/venv
COPY pyproject.toml ./
COPY app ./app
RUN /opt/venv/bin/python -m pip install --no-cache-dir .

FROM python:3.12.12-slim-bookworm
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /srv
RUN groupadd --system booking && useradd --system --gid booking booking
COPY --from=build /opt/venv /opt/venv
COPY alembic.ini openapi.yaml entrypoint.sh ./
COPY alembic ./alembic
COPY stub_calendar ./stub_calendar
RUN chmod -R a+rX /srv
USER booking
EXPOSE 8000 9000
CMD ["/bin/sh", "/srv/entrypoint.sh"]
