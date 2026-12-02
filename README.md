# dalba-uk · TikTok Shop → Supabase

TikTok Shop Partner Center Open API(UK 샵)에서 데이터를 가져와 Supabase(Postgres)에 쌓습니다.

```
TikTok Shop API ──(GitHub Actions, 3시간마다)──▶ Supabase  tiktok 스키마 (원본 JSON, 주문ID 기준 덮어쓰기)
                                                   └─▶ 뷰 ─▶ 구글 시트 / 대시보드
```

## 구조

| 경로 | 역할 |
|---|---|
| `src/tts/signer.py` | API 요청 서명(HMAC-SHA256) |
| `src/tts/client.py` | API 클라이언트 (재시도, 페이지 넘김) |
| `src/tts/auth.py` | 토큰 발급·자동 갱신 |
| `src/tts/db.py` | Supabase 연결, upsert, 수집 시점 기록 |
| `src/tts/syncers.py` | 데이터 종류별 증분 수집 (주문·반품·정산·제휴 주문·Analytics) |
| `src/tts/sync.py` | 샵별로 수집 실행, 한 종류가 실패해도 나머지는 계속 |
| `supabase/migrations/` | 테이블·뷰 정의 SQL |

`tiktok` 스키마의 테이블 (public이 아니라서 Supabase REST API로 외부에 노출되지 않음, RLS도 켜 둠)
- `orders_raw`: 주문 1건 = 1행, 원본 전체는 `payload`(jsonb). 상태가 바뀌면 같은 행이 갱신됩니다.
- `v_order_lines`: 주문 상품 단위로 펼친 분석용 뷰
- `returns_raw`: 반품·환불
- `finance_statements` / `finance_transactions`: 정산서(일별) / 정산 거래 내역(주문별 매출·수수료·배송비·조정)
- `affiliate_orders_raw`: 제휴(크리에이터) 주문과 커미션. 매일 1회 최근 30일 재수집
  - ⚠️ 현재 앱에 제휴(Affiliate) 권한이 없어 기본 수집에서 제외됨 (`sync affiliate_orders`로 수동 실행)
- `analytics_shop_daily` / `analytics_product_daily` / `analytics_sku_daily`: 셀러센터 성과 지표(일별)
- `sync_state`: 샵별·데이터별 마지막 수집 시점
- `auth_tokens`: TikTok access/refresh 토큰

## 최초 설정

1. **Supabase 프로젝트 생성**: 리전은 UK 샵이니 **London (eu-west-2)** 추천.
2. **연결 문자열**: Project Settings → Database → Connection string → **Session pooler** 복사
   (Direct connection은 IPv6 전용이라 GitHub Actions에서 접속이 안 됩니다)
3. **토큰 발급 (1회)**: Partner Center에서 앱의 샵 인증 링크로 셀러 승인 → 리다이렉트 URL의 `code` 값으로
   ```bash
   PYTHONPATH=src python -m tts authorize <auth_code>
   ```
   테이블 생성도 이때 자동으로 됩니다. 이후 토큰은 실행할 때마다 자동 갱신됩니다.
4. **GitHub Secrets**: `TTS_APP_KEY`, `TTS_APP_SECRET`, `DATABASE_URL`(Supabase에서 복사한 주소 그대로), `DB_PASSWORD`(DB 비밀번호)
5. Actions → *TikTok Shop sync* → **Run workflow**로 첫 실행 (기본 최근 90일 백필)

## 로컬 실행

```bash
pip install -r requirements.txt
cp .env.example .env   # 값 채우기
set -a; source .env; set +a
PYTHONPATH=src python -m tts sync              # 전부
PYTHONPATH=src python -m tts sync finance      # 특정 종류만
```

테스트: `pytest` (DB 테스트는 `TEST_DATABASE_URL`에 빈 Postgres를 지정했을 때만 실행. 실행 시 `tiktok` 스키마를 지우고 다시 만드니 운영 DB에 쓰지 마세요)

주문은 첫 실행 시 최근 `BACKFILL_DAYS`(90)일, 나머지는 `START_DATE`(2026-11-01)부터 가져옵니다.

## 다음 단계
- 상품/재고, 영상·LIVE 성과 수집 추가
- 구글 시트로 일별 요약 내보내기
