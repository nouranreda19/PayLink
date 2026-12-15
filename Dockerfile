FROM python:3.13-slim-bookworm

WORKDIR /code

# Install Microsoft ODBC Driver 18 for SQL Server.
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gnupg \
        unixodbc \
        unixodbc-dev; \
    . /etc/os-release; \
    DEBIAN_VERSION="${VERSION_ID%%.*}"; \
    curl -fsSLO "https://packages.microsoft.com/config/debian/${DEBIAN_VERSION}/packages-microsoft-prod.deb"; \
    dpkg -i packages-microsoft-prod.deb; \
    rm packages-microsoft-prod.deb; \
    apt-get update; \
    ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18; \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source code.
COPY ./app ./app
COPY ./mock_billers ./mock_billers

# Copy Alembic configuration and database migrations.
COPY ./alembic.ini ./alembic.ini
COPY ./migrations ./migrations

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]