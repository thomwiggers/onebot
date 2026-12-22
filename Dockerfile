FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Use the Python of the base image, and install into /app/.venv
ENV UV_PYTHON_DOWNLOADS=never
ENV PATH="/app/.venv/bin:$PATH"

# Install dependencies first for caching. --locked installs the versions from
# uv.lock, which are the ones CI tested, and fails if the lockfile is outdated.
COPY pyproject.toml uv.lock /app/
RUN uv sync --no-cache --locked --no-dev --no-install-project

# Copy application and install it
COPY . /app
RUN uv sync --no-cache --locked --no-dev --no-editable

RUN useradd -m onebot && mkdir /config && chown onebot:onebot /config
USER onebot

CMD ["onebot", "/config/config.ini"]
