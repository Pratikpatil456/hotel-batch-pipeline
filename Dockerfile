FROM apache/airflow:2.10.3-python3.12
WORKDIR /opt/airflow/project
# Same library versions Airflow 2.10.3 is tested with (this is what the pipeline was tested against)
RUN pip install --no-cache-dir --constraint https://raw.githubusercontent.com/apache/airflow/constraints-2.10.3/constraints-3.12.txt \
    "pandas>=2.1,<3" "psycopg2-binary>=2.9" "requests>=2.31"
COPY --chown=airflow:root . .
ENV PYTHONPATH=/opt/airflow/project \
    AIRFLOW__CORE__DAGS_FOLDER=/opt/airflow/project/dags \
    AIRFLOW__CORE__LOAD_EXAMPLES=false
