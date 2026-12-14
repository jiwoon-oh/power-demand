\set ON_ERROR_STOP on
\getenv airflow_password AIRFLOW_DB_PASSWORD
\getenv project_password PROJECT_DB_PASSWORD

CREATE ROLE airflow_meta LOGIN PASSWORD :'airflow_password';
CREATE ROLE grid_project LOGIN PASSWORD :'project_password';

CREATE DATABASE airflow_meta OWNER airflow_meta;
CREATE DATABASE grid_project OWNER grid_project;
REVOKE CONNECT ON DATABASE airflow_meta FROM PUBLIC;
REVOKE CONNECT ON DATABASE grid_project FROM PUBLIC;
