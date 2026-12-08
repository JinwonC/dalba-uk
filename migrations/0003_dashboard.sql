-- 영상 대시보드(DALBA-CHECK 사이트)가 읽는 테이블.
-- 사이트의 Cloudflare Worker가 미국 DB(dalba-tiktok-data)와 똑같은 구조로 이 DB를 읽는다 (마켓 = UK).
-- analytics_video_daily(원본)에서 날짜별로 뽑아 채운다 (Database.publish_videos).
-- 검수·리테이너 테이블(reviews, retainers, paid_videos)은 Worker가 직접 만든다.

CREATE TABLE IF NOT EXISTS videos (
  video_id TEXT PRIMARY KEY, title TEXT, username TEXT, post_time TEXT, updated_at INTEGER);
CREATE INDEX IF NOT EXISTS idx_videos_post ON videos(post_time);

CREATE TABLE IF NOT EXISTS video_daily (
  date TEXT NOT NULL, video_id TEXT NOT NULL,
  gmv REAL, views INTEGER, sku_orders INTEGER, units_sold INTEGER, ctr REAL,
  PRIMARY KEY (date, video_id));
CREATE INDEX IF NOT EXISTS idx_vd_video ON video_daily(video_id);

CREATE TABLE IF NOT EXISTS products (product_id TEXT PRIMARY KEY, name TEXT);

CREATE TABLE IF NOT EXISTS video_products (
  video_id TEXT NOT NULL, product_id TEXT NOT NULL, PRIMARY KEY (video_id, product_id));
CREATE INDEX IF NOT EXISTS idx_vp_product ON video_products(product_id);

CREATE TABLE IF NOT EXISTS sync_log (date TEXT PRIMARY KEY, videos INTEGER, synced_at INTEGER);
