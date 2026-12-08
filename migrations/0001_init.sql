-- Cloudflare D1 (SQLite) 스키마. 여러 번 실행해도 안전합니다.
-- 시간 컬럼은 UTC 'YYYY-MM-DD HH:MM:SS' 텍스트, payload 는 API 원본 JSON 텍스트입니다.
-- JSON 값은 json_extract(payload, '$.필드') 또는 payload ->> '$.필드' 로 꺼냅니다.

CREATE TABLE IF NOT EXISTS auth_tokens (
  app_key     TEXT PRIMARY KEY,
  data        TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_state (
  shop_id     TEXT NOT NULL,
  entity      TEXT NOT NULL,
  cursor_ts   TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  PRIMARY KEY (shop_id, entity)
);

-- 주문: 주문 1건 = 1행, 상태가 바뀌면 같은 행을 갱신
CREATE TABLE IF NOT EXISTS orders_raw (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_raw_create_idx ON orders_raw (create_time);
CREATE INDEX IF NOT EXISTS orders_raw_update_idx ON orders_raw (update_time);

-- 반품·환불
CREATE TABLE IF NOT EXISTS returns_raw (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS returns_raw_order_idx ON returns_raw (json_extract(payload, '$.order_id'));

-- 정산서 (txn_synced_at: 거래 내역까지 가져왔는지)
CREATE TABLE IF NOT EXISTS finance_statements (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  txn_synced_at TEXT
);

-- 정산 거래 내역 (주문별 매출·수수료·배송비·조정)
CREATE TABLE IF NOT EXISTS finance_transactions (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  statement_id TEXT
);
CREATE INDEX IF NOT EXISTS finance_txn_stmt_idx ON finance_transactions (statement_id);
CREATE INDEX IF NOT EXISTS finance_txn_order_idx ON finance_transactions (json_extract(payload, '$.order_id'));

-- 제휴(크리에이터) 주문
CREATE TABLE IF NOT EXISTS affiliate_orders_raw (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL
);

-- Analytics 일별
CREATE TABLE IF NOT EXISTS analytics_shop_daily (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  date TEXT
);
CREATE TABLE IF NOT EXISTS analytics_product_daily (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  date TEXT, product_id TEXT
);
CREATE TABLE IF NOT EXISTS analytics_sku_daily (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  date TEXT, product_id TEXT, sku_id TEXT
);
CREATE INDEX IF NOT EXISTS analytics_product_daily_date_idx ON analytics_product_daily (date);
CREATE INDEX IF NOT EXISTS analytics_sku_daily_date_idx ON analytics_sku_daily (date);

-- 분석용: 주문 상품(line item) 단위로 펼친 뷰
DROP VIEW IF EXISTS v_order_lines;
CREATE VIEW v_order_lines AS
SELECT
  o.id                                                    AS order_id,
  o.shop_id,
  o.create_time,
  o.update_time,
  json_extract(o.payload, '$.status')                     AS order_status,
  json_extract(o.payload, '$.payment.currency')           AS currency,
  CAST(json_extract(o.payload, '$.payment.total_amount') AS REAL) AS order_total,
  json_extract(li.value, '$.id')                          AS line_item_id,
  json_extract(li.value, '$.product_id')                  AS product_id,
  json_extract(li.value, '$.product_name')                AS product_name,
  json_extract(li.value, '$.sku_id')                      AS sku_id,
  json_extract(li.value, '$.seller_sku')                  AS seller_sku,
  json_extract(li.value, '$.display_status')              AS line_status,
  CAST(json_extract(li.value, '$.sale_price') AS REAL)        AS sale_price,
  CAST(json_extract(li.value, '$.original_price') AS REAL)    AS original_price,
  CAST(json_extract(li.value, '$.seller_discount') AS REAL)   AS seller_discount,
  CAST(json_extract(li.value, '$.platform_discount') AS REAL) AS platform_discount
FROM orders_raw o, json_each(o.payload, '$.line_items') AS li;
