-- 영상(크리에이터 포함) 일별 성과, 상품별 상위 크리에이터·콘텐츠

-- 영상 일별 성과 (account_type: OFFICIAL_ACCOUNTS / MARKETING_ACCOUNTS / AFFILIATE_ACCOUNTS)
CREATE TABLE IF NOT EXISTS analytics_video_daily (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  date TEXT, video_id TEXT, account_type TEXT, username TEXT
);
CREATE INDEX IF NOT EXISTS analytics_video_daily_date_idx ON analytics_video_daily (date);
CREATE INDEX IF NOT EXISTS analytics_video_daily_user_idx ON analytics_video_daily (username);

-- 상품 성과 상세 일별 (top_creators, top_contents, 별점 포함)
CREATE TABLE IF NOT EXISTS analytics_product_detail_daily (
  id TEXT PRIMARY KEY, shop_id TEXT NOT NULL,
  create_time TEXT, update_time TEXT, ingested_at TEXT NOT NULL, payload TEXT NOT NULL,
  date TEXT, product_id TEXT
);
CREATE INDEX IF NOT EXISTS analytics_product_detail_daily_date_idx ON analytics_product_detail_daily (date);

-- 영상 × 상품: 어떤 영상(누가 올린)이 어떤 상품을 걸었는지 (GMV는 영상 전체 기준)
DROP VIEW IF EXISTS v_video_products;
CREATE VIEW v_video_products AS
SELECT
  v.date, v.video_id, v.account_type, v.username,
  json_extract(v.payload, '$.title')            AS video_title,
  json_extract(v.payload, '$.video_post_time')  AS video_post_time,
  json_extract(v.payload, '$.views')            AS views,
  CAST(json_extract(v.payload, '$.gmv.amount') AS REAL) AS video_gmv,
  json_extract(v.payload, '$.items_sold')       AS video_items_sold,
  json_extract(p.value, '$.id')                 AS product_id,
  json_extract(p.value, '$.name')               AS product_name
FROM analytics_video_daily v, json_each(v.payload, '$.products') p;

-- 상품별 일별 상위 크리에이터
DROP VIEW IF EXISTS v_product_top_creators;
CREATE VIEW v_product_top_creators AS
SELECT
  d.date, d.product_id,
  json_extract(c.value, '$.creator_name')    AS creator_name,
  json_extract(c.value, '$.creator_open_id') AS creator_open_id,
  CAST(json_extract(c.value, '$.gmv.amount') AS REAL) AS gmv,
  json_extract(c.value, '$.items_sold')      AS items_sold
FROM analytics_product_detail_daily d, json_each(d.payload, '$.top_creators') c;

-- 상품별 일별 상위 콘텐츠 (영상/LIVE)
DROP VIEW IF EXISTS v_product_top_contents;
CREATE VIEW v_product_top_contents AS
SELECT
  d.date, d.product_id,
  json_extract(t.value, '$.type')                AS content_type,
  json_extract(c.value, '$.content_id')          AS content_id,
  CAST(json_extract(c.value, '$.gmv.amount') AS REAL) AS gmv,
  json_extract(c.value, '$.items_sold')          AS items_sold
FROM analytics_product_detail_daily d,
     json_each(d.payload, '$.top_contents') t,
     json_each(t.value, '$.contents') c;
