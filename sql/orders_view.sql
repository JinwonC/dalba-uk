-- 분석/시트용 평탄화 뷰. 데이터셋 이름은 환경에 맞게 바꾸세요.
CREATE OR REPLACE VIEW `tiktok_shop_uk.v_order_lines` AS
SELECT
  o.id AS order_id,
  o.shop_id,
  o.create_time,
  o.update_time,
  JSON_VALUE(o.payload, '$.status') AS order_status,
  JSON_VALUE(o.payload, '$.payment.currency') AS currency,
  SAFE_CAST(JSON_VALUE(o.payload, '$.payment.total_amount') AS NUMERIC) AS order_total,
  JSON_VALUE(li, '$.id') AS line_item_id,
  JSON_VALUE(li, '$.product_id') AS product_id,
  JSON_VALUE(li, '$.product_name') AS product_name,
  JSON_VALUE(li, '$.sku_id') AS sku_id,
  JSON_VALUE(li, '$.seller_sku') AS seller_sku,
  JSON_VALUE(li, '$.display_status') AS line_status,
  SAFE_CAST(JSON_VALUE(li, '$.sale_price') AS NUMERIC) AS sale_price,
  SAFE_CAST(JSON_VALUE(li, '$.original_price') AS NUMERIC) AS original_price,
  SAFE_CAST(JSON_VALUE(li, '$.seller_discount') AS NUMERIC) AS seller_discount,
  SAFE_CAST(JSON_VALUE(li, '$.platform_discount') AS NUMERIC) AS platform_discount
FROM `tiktok_shop_uk.orders_raw` o,
UNNEST(JSON_QUERY_ARRAY(o.payload, '$.line_items')) AS li;
