from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# The pipeline has its own virtual environment, isolated from Airflow's dependencies.
CLI = "/home/airflow/pipeline/bin/fraud-dw"

with DAG(
    dag_id="fraud_warehouse",
    description="Load card transactions and validate the warehouse",
    schedule="@daily",
    start_date=datetime(2025, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={
        "retries": 2,
        "retry_delay": timedelta(minutes=1),
        "execution_timeout": timedelta(hours=1),
    },
    tags=["fraud"],
) as dag:
    migrate = BashOperator(task_id="migrate", bash_command=f"{CLI} migrate")
    ingest = BashOperator(task_id="ingest", bash_command=f"{CLI} ingest /data/incoming")
    load = BashOperator(task_id="load", bash_command=f"{CLI} load")
    check = BashOperator(task_id="check", bash_command=f"{CLI} check", retries=0)

    migrate >> ingest >> load >> check
