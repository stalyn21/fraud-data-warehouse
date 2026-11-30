FROM apache/airflow:3.4.0-python3.12

USER airflow
WORKDIR /home/airflow/src
COPY --chown=airflow:root pyproject.toml uv.lock README.md ./
COPY --chown=airflow:root src ./src
RUN UV_PROJECT_ENVIRONMENT=/home/airflow/pipeline uv sync --frozen --no-dev --no-editable
WORKDIR /opt/airflow
COPY --chown=airflow:root dags ./dags
