-- TikTok Shop 데이터 전용 스키마.
-- public 스키마가 아니라서 Supabase REST(PostgREST)로 외부에 노출되지 않습니다.
CREATE SCHEMA IF NOT EXISTS tiktok;

-- 앱 토큰 (access/refresh). 실행할 때마다 자동 갱신됨.
CREATE TABLE IF NOT EXISTS tiktok.auth_tokens (
  app_key     text PRIMARY KEY,
  data        jsonb NOT NULL,
  updated_at  timestamptz NOT NULL DEFAULT now()
);

-- 샵별·데이터별 마지막 수집 시점
CREATE TABLE IF NOT EXISTS tiktok.sync_state (
  shop_id     text NOT NULL,
  entity      text NOT NULL,
  cursor_ts   timestamptz NOT NULL,
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (shop_id, entity)
);

-- 주문 원본: 주문 1건 = 1행, 상태가 바뀌면 같은 행을 갱신
CREATE TABLE IF NOT EXISTS tiktok.orders_raw (
  id           text PRIMARY KEY,
  shop_id      text NOT NULL,
  create_time  timestamptz,
  update_time  timestamptz,
  ingested_at  timestamptz NOT NULL DEFAULT now(),
  payload      jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_raw_shop_create_idx ON tiktok.orders_raw (shop_id, create_time);
CREATE INDEX IF NOT EXISTS orders_raw_update_idx ON tiktok.orders_raw (update_time);

-- 혹시 스키마를 노출하더라도 기본 차단
ALTER TABLE tiktok.auth_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.sync_state  ENABLE ROW LEVEL SECURITY;
ALTER TABLE tiktok.orders_raw  ENABLE ROW LEVEL SECURITY;

-- 분석/시트용: 주문 상품(line item) 단위로 펼친 뷰
CREATE OR REPLACE VIEW tiktok.v_order_lines
WITH (security_invoker = true) AS
SELECT
  o.id                                        AS order_id,
  o.shop_id,
  o.create_time,
  o.update_time,
  o.payload->>'status'                        AS order_status,
  o.payload#>>'{payment,currency}'            AS currency,
  (o.payload#>>'{payment,total_amount}')::numeric AS order_total,
  li->>'id'                                   AS line_item_id,
  li->>'product_id'                           AS product_id,
  li->>'product_name'                         AS product_name,
  li->>'sku_id'                               AS sku_id,
  li->>'seller_sku'                           AS seller_sku,
  li->>'display_status'                       AS line_status,
  (li->>'sale_price')::numeric                AS sale_price,
  (li->>'original_price')::numeric            AS original_price,
  (li->>'seller_discount')::numeric           AS seller_discount,
  (li->>'platform_discount')::numeric         AS platform_discount
FROM tiktok.orders_raw o
CROSS JOIN LATERAL jsonb_array_elements(coalesce(o.payload->'line_items', '[]'::jsonb)) AS li;
