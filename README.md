# dalba-uk · TikTok Shop → Cloudflare D1

TikTok Shop Partner Center Open API(UK 샵)에서 데이터를 가져와 Cloudflare D1(SQLite)에 쌓습니다.

```
TikTok Shop API ──(GitHub Actions, 3시간마다)──▶ Cloudflare D1 `tiktok-shop-uk` (원본 JSON, ID 기준 덮어쓰기)
                                                   └─▶ 뷰 ─▶ 구글 시트 / 대시보드
```

## 구조

| 경로 | 역할 |
|---|---|
| `src/tts/signer.py` | API 요청 서명(HMAC-SHA256) |
| `src/tts/client.py` | API 클라이언트 (재시도, 페이지 넘김) |
| `src/tts/auth.py` | 토큰 발급·자동 갱신 |
| `src/tts/db.py` | D1 연결(HTTP API), upsert, 수집 시점 기록 |
| `src/tts/syncers.py` | 데이터 종류별 증분 수집 (주문·반품·정산·제휴 주문·Analytics) |
| `src/tts/sync.py` | 샵별로 수집 실행, 한 종류가 실패해도 나머지는 계속 |
| `migrations/` | 테이블·뷰 정의 SQL (실행할 때마다 자동 적용) |

테이블 (`payload`는 API 원본 JSON 텍스트, 시간은 UTC `YYYY-MM-DD HH:MM:SS`)
- `orders_raw`: 주문 1건 = 1행. 상태가 바뀌면 같은 행이 갱신됩니다.
- `v_order_lines`: 주문 상품 단위로 펼친 분석용 뷰
- `returns_raw`: 반품·환불
- `finance_statements` / `finance_transactions`: 정산서 / 정산 거래 내역(주문별 매출·수수료·배송비·조정)
- `affiliate_orders_raw`: 제휴(크리에이터) 주문과 커미션. 매일 1회 최근 30일 재수집
  - ⚠️ 현재 앱에 제휴(Affiliate) 권한이 없어 기본 수집에서 제외됨 (`sync affiliate_orders`로 수동 실행)
- `analytics_shop_daily` / `analytics_product_daily` / `analytics_sku_daily`: 셀러센터 성과 지표(일별)
- `analytics_video_daily`: 영상 일별 성과 (`account_type`: AFFILIATE_ACCOUNTS=크리에이터 영상, OFFICIAL/MARKETING=자사 계정)
- `analytics_product_detail_daily`: 상품별 일별 상위 크리에이터·상위 콘텐츠·별점
  - 뷰 `v_video_products`(영상×상품), `v_product_top_creators`, `v_product_top_contents`
- `sync_state`: 샵별·데이터별 마지막 수집 시점
- `auth_tokens`: TikTok access/refresh 토큰

JSON 값 꺼내기 예: `SELECT json_extract(payload, '$.status') FROM orders_raw`

## 최초 설정

1. **Cloudflare API 토큰**: My Profile → API Tokens → Create Token → Custom token, 권한 **Account · D1 · Edit**
2. **GitHub Secrets**: `TTS_APP_KEY`, `TTS_APP_SECRET`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`
   - D1 데이터베이스 `tiktok-shop-uk`는 첫 실행 때 자동으로 서유럽(weur)에 생성됩니다.
3. **토큰 발급 (1회)**: Partner Center 앱의 승인 링크로 셀러 승인 → 리다이렉트 URL의 `code` 값을
   Actions → *TikTok Shop authorize (1회)* 에 입력해 실행. 이후 토큰은 실행할 때마다 자동 갱신됩니다.
   - Supabase를 쓰던 기존 설정에서 옮겨 온 경우, `DATABASE_URL`/`DB_PASSWORD` 시크릿이 있으면 첫 실행 때 토큰을 자동으로 가져옵니다.
4. Actions → *TikTok Shop sync* → **Run workflow**로 첫 실행

## 로컬 실행

```bash
pip install -r requirements.txt
cp .env.example .env   # 값 채우기
set -a; source .env; set +a
PYTHONPATH=src python -m tts sync              # 전부
PYTHONPATH=src python -m tts sync finance      # 특정 종류만
```

테스트: `pytest` (D1과 같은 SQLite로 로컬에서 실행, 네트워크 불필요)

주문은 첫 실행 시 최근 `BACKFILL_DAYS`(90)일, 나머지는 `START_DATE`(2026-11-01)부터 가져옵니다.

## 다음 단계
- 상품/재고, 영상·LIVE 성과 수집 추가
- 구글 시트로 일별 요약 내보내기
