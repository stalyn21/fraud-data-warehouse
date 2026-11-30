# Fraud Data Warehouse

[![CI](https://github.com/stalyn21/fraud-data-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/stalyn21/fraud-data-warehouse/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**[English version](README.md)**

Pipeline incremental que lleva transacciones con tarjeta desde archivos CSV hasta una base normalizada y un esquema estrella, con controles de calidad de datos. Hecho con PostgreSQL 17, Python y Airflow 3.

## Arquitectura

```mermaid
flowchart LR
  CSV[Archivos CSV] --> V[Validar y<br/>tokenizar tarjetas]
  V -->|filas válidas| OLTP[(oltp<br/>normalizado)]
  V -->|línea y motivo| OPS[(ops<br/>auditoría)]
  OLTP -->|filas tras el watermark| DW[(dw<br/>esquema estrella)]
  DW --> MART[mart<br/>vistas]
  DW --> Q[Controles de calidad] --> OPS
```

Airflow ejecuta `migrate → ingest → load → check` cada día. Cada paso también es un comando de la CLI `fraud-dw`.

```mermaid
erDiagram
  dim_date ||--o{ fact_transaction : date_key
  dim_customer ||--o{ fact_transaction : customer_key
  dim_merchant ||--o{ fact_transaction : merchant_key
  fact_transaction {
    text trans_num PK
    timestamp occurred_at
    smallint hour
    numeric amount
    smallint customer_age
    numeric distance_km
    boolean is_fraud
  }
  dim_customer {
    int customer_key PK
    int customer_id
    text city
    text job
    boolean is_current
  }
```

## Decisiones de diseño

| Problema | Solución |
|---|---|
| Un archivo llega dos veces | Se identifica por SHA-256 y se omite |
| Una fila llega dos veces | Upsert por `trans_num`; las filas sin cambios no se reprocesan |
| Transacciones y etiquetas de fraude tardías | El watermark sigue el orden de llegada, no la fecha del evento |
| Un cliente se muda o cambia de trabajo | Dimensión versionada; cada hecho conserva la versión con la que se registró |
| Un paso falla a la mitad | Cada archivo y cada carga es una sola transacción de base de datos |
| Dos ejecuciones se solapan | Las escrituras se serializan con un advisory lock de PostgreSQL |
| Datos inválidos | Se rechazan las filas; si superan el 5 %, se revierte el archivo completo |
| Datos personales | Las tarjetas se convierten en tokens HMAC con clave; nombres y calles nunca se guardan |
| Variables para modelos | `mart.transaction_features` solo usa transacciones anteriores, sin fuga de etiquetas |

De las filas rechazadas se guarda la línea y el motivo, nunca su contenido.

## Inicio rápido

Requiere Docker con Compose y OpenSSL.

```bash
git clone https://github.com/stalyn21/fraud-data-warehouse.git
cd fraud-data-warehouse
./docker/create-env.sh
docker compose up --build -d --wait
```

Genera datos de ejemplo y ejecuta el pipeline. Esta parte requiere además [uv](https://docs.astral.sh/uv/):

```bash
uv run fraud-dw generate data/incoming/sample.csv --rows 20000
docker compose exec airflow airflow dags unpause fraud_warehouse
```

Sigue la ejecución en <http://localhost:8088> y luego consulta el resultado:

```bash
docker compose exec postgres psql -U warehouse -c 'SELECT * FROM mart.fraud_by_category'
```

Para ejecutarlo a demanda, sin Airflow:

```bash
docker compose exec airflow /home/airflow/pipeline/bin/fraud-dw run /data/incoming
```

Eliminar todo, incluidos los datos: `docker compose down -v`.

### Usar el dataset de Kaggle

El pipeline acepta los archivos de [Credit Card Transactions Fraud Detection](https://www.kaggle.com/datasets/kartik2112/fraud-detection), un dataset simulado. Copia `fraudTrain.csv` o `fraudTest.csv` en `data/incoming/`. No se incluyen en este repositorio.

## Estructura

```
├── dags/                  DAG de Airflow
├── docker/                Preparación de la base y del entorno
├── src/fraud_dw/
│   ├── sql/               Migraciones y transformaciones
│   ├── validation.py      Validación de filas y tokenización
│   ├── ingest.py          CSV → oltp
│   ├── load.py            oltp → dw
│   ├── quality.py         Controles de calidad
│   ├── generate.py        Datos sintéticos
│   └── cli.py             Comandos
└── tests/                 Tests contra un PostgreSQL real
```

## Calidad de datos

Cada ejecución guarda sus resultados en `ops.quality_result`. Los errores hacen fallar la ejecución; las advertencias solo se registran.

| Control | Severidad |
|---|---|
| `warehouse_is_not_empty` | error |
| `facts_match_source` | error |
| `derived_date_is_consistent` | error |
| `one_current_version_per_customer` | error |
| `no_future_transactions` | error |
| `plausible_customer_age` | advertencia |
| `plausible_fraud_rate` | advertencia |

## Desarrollo

```bash
uv sync
docker compose up -d --wait postgres
export TEST_DATABASE_URL="postgresql://warehouse:$(grep ^POSTGRES_PASSWORD= .env | cut -d= -f2)@localhost:55432/fraud_test"
uv run ruff check && uv run ruff format --check && uv run mypy
uv run pytest --cov=fraud_dw
```

Los tests borran todos los esquemas, por eso solo corren en bases cuyo nombre termina en `_test`.

## Limitaciones

- Airflow corre en un solo contenedor sin login, publicado solo en localhost. No es un despliegue de producción.
- El pipeline se conecta con el dueño de la base; en producción conviene separar roles.
- Una corrección que llega después siempre gana, aunque su archivo sea más antiguo.
- No se propagan los borrados del origen.
- Cambiar `CARD_HASH_KEY` genera un token nuevo para cada tarjeta y rompe el historial de clientes.
- Se conservan los últimos cuatro dígitos, fechas de nacimiento y ubicaciones, así que el warehouse aún contiene datos personales.

## Licencia

[MIT](LICENSE)
