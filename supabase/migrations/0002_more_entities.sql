-- 반품, 정산, 제휴 주문, Analytics 원본 테이블.
-- 모든 테이블은 같은 기본 형태: id(PK), shop_id, create_time, update_time, ingested_at, payload(jsonb)

CREATE TABLE IF NOT EXISTS tiktok.returns_raw (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS returns_raw_order_idx ON tiktok.returns_raw ((payload->>'order_id'));

-- 정산서 (하루 단위). txn_synced_at: 거래 내역까지 가져왔는지 표시
CREATE TABLE IF NOT EXISTS tiktok.finance_statements (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL,
  txn_synced_at timestamptz
);

-- 정산 거래 내역 (주문별 매출·수수료·배송비·조정)
CREATE TABLE IF NOT EXISTS tiktok.finance_transactions (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL,
  statement_id text
);
CREATE INDEX IF NOT EXISTS finance_txn_order_idx ON tiktok.finance_transactions ((payload->>'order_id'));
CREATE INDEX IF NOT EXISTS finance_txn_stmt_idx ON tiktok.finance_transactions (statement_id);

-- 제휴(크리에이터) 주문: 크리에이터·커미션 정보
CREATE TABLE IF NOT EXISTS tiktok.affiliate_orders_raw (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL
);

-- Analytics: 샵 일별 / 상품 일별 / SKU 일별 (id = 날짜 또는 날짜:상품ID)
CREATE TABLE IF NOT EXISTS tiktok.analytics_shop_daily (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL,
  date date
);
CREATE TABLE IF NOT EXISTS tiktok.analytics_product_daily (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL,
  date date, product_id text
);
CREATE TABLE IF NOT EXISTS tiktok.analytics_sku_daily (
  id text PRIMARY KEY, shop_id text NOT NULL,
  create_time timestamptz, update_time timestamptz,
  ingested_at timestamptz NOT NULL DEFAULT now(), payload jsonb NOT NULL,
  date date, product_id text, sku_id text
);
CREATE INDEX IF NOT EXISTS analytics_product_daily_date_idx ON tiktok.analytics_product_daily (date);
CREATE INDEX IF NOT EXISTS analytics_sku_daily_date_idx ON tiktok.analytics_sku_daily (date);

ALTER TABLE tiktok.returns_raw             ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.finance_statements      ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.finance_transactions    ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.affiliate_orders_raw    ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.analytics_shop_daily    ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.analytics_product_daily ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.analytics_sku_daily     ENABLE ROW LEVEL SECURITY;
