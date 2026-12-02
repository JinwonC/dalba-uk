"""BigQuery storage: raw JSON per entity, upserted by id via MERGE."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from google.cloud import bigquery

from .config import Config

STAGING_SCHEMA = [
    bigquery.SchemaField("id", "STRING", mode="REQUIRED"),
    bigquery.SchemaField("shop_id", "STRING"),
    bigquery.SchemaField("create_time", "TIMESTAMP"),
    bigquery.SchemaField("update_time", "TIMESTAMP"),
    bigquery.SchemaField("payload", "STRING"),
]


class Warehouse:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = bigquery.Client(project=cfg.gcp_project, location=cfg.bq_location)
        self.dataset = f"{cfg.gcp_project}.{cfg.bq_dataset}"

    def ensure_schema(self) -> None:
        ds = bigquery.Dataset(self.dataset)
        ds.location = self.cfg.bq_location
        self.client.create_dataset(ds, exists_ok=True)
        self.client.query(
            f"""
            CREATE TABLE IF NOT EXISTS `{self.dataset}.orders_raw` (
              id STRING NOT NULL,
              shop_id STRING,
              create_time TIMESTAMP,
              update_time TIMESTAMP,
              ingested_at TIMESTAMP,
              payload JSON
            )
            PARTITION BY DATE(create_time)
            CLUSTER BY id;

            CREATE TABLE IF NOT EXISTS `{self.dataset}.sync_state` (
              shop_id STRING NOT NULL,
              entity STRING NOT NULL,
              cursor_ts TIMESTAMP,
              updated_at TIMESTAMP
            );
            """
        ).result()

    # ---- sync cursor -----------------------------------------------------

    def get_cursor(self, shop_id: str, entity: str) -> datetime | None:
        rows = list(
            self.client.query(
                f"SELECT cursor_ts FROM `{self.dataset}.sync_state` WHERE shop_id=@s AND entity=@e",
                job_config=bigquery.QueryJobConfig(
                    query_parameters=[
                        bigquery.ScalarQueryParameter("s", "STRING", shop_id),
                        bigquery.ScalarQueryParameter("e", "STRING", entity),
                    ]
                ),
            ).result()
        )
        return rows[0].cursor_ts if rows else None

    def set_cursor(self, shop_id: str, entity: str, cursor: datetime) -> None:
        self.client.query(
            f"""
            MERGE `{self.dataset}.sync_state` t
            USING (SELECT @s AS shop_id, @e AS entity, @c AS cursor_ts) s
            ON t.shop_id = s.shop_id AND t.entity = s.entity
            WHEN MATCHED THEN UPDATE SET cursor_ts = s.cursor_ts, updated_at = CURRENT_TIMESTAMP()
            WHEN NOT MATCHED THEN INSERT (shop_id, entity, cursor_ts, updated_at)
              VALUES (s.shop_id, s.entity, s.cursor_ts, CURRENT_TIMESTAMP())
            """,
            job_config=bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("s", "STRING", shop_id),
                    bigquery.ScalarQueryParameter("e", "STRING", entity),
                    bigquery.ScalarQueryParameter("c", "TIMESTAMP", cursor),
                ]
            ),
        ).result()

    # ---- upsert ----------------------------------------------------------

    def upsert_raw(self, table: str, shop_id: str, records: list[dict]) -> int:
        if not records:
            return 0
        rows = [
            {
                "id": str(r["id"]),
                "shop_id": shop_id,
                "create_time": _ts(r.get("create_time")),
                "update_time": _ts(r.get("update_time")),
                "payload": json.dumps(r, ensure_ascii=False),
            }
            for r in records
        ]
        staging = f"{self.dataset}._stg_{table}_{uuid.uuid4().hex[:8]}"
        self.client.load_table_from_json(
            rows,
            staging,
            job_config=bigquery.LoadJobConfig(schema=STAGING_SCHEMA, write_disposition="WRITE_TRUNCATE"),
        ).result()
        try:
            self.client.query(
                f"""
                MERGE `{self.dataset}.{table}` t
                USING (
                  SELECT * FROM `{staging}`
                  WHERE TRUE
                  QUALIFY ROW_NUMBER() OVER (PARTITION BY id ORDER BY update_time DESC) = 1
                ) s
                ON t.id = s.id
                WHEN MATCHED AND s.update_time >= t.update_time THEN UPDATE SET
                  shop_id = s.shop_id, create_time = s.create_time, update_time = s.update_time,
                  ingested_at = CURRENT_TIMESTAMP(), payload = PARSE_JSON(s.payload)
                WHEN NOT MATCHED THEN INSERT (id, shop_id, create_time, update_time, ingested_at, payload)
                  VALUES (s.id, s.shop_id, s.create_time, s.update_time, CURRENT_TIMESTAMP(), PARSE_JSON(s.payload))
                """
            ).result()
        finally:
            self.client.delete_table(staging, not_found_ok=True)
        return len(rows)


def _ts(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
