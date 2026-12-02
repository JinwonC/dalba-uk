# dalba-uk · TikTok Shop → BigQuery

TikTok Shop Partner Center Open API(UK 샵)에서 데이터를 가져와 BigQuery에 쌓습니다.

```
TikTok Shop API ──(GitHub Actions, 3시간마다)──▶ BigQuery (원본 JSON, 주문ID 기준 덮어쓰기)
                                                   └─▶ 뷰 ─▶ 구글 시트 / Looker Studio
```

## 구조

| 경로 | 역할 |
|---|---|
| `src/tts/signer.py` | API 요청 서명(HMAC-SHA256) |
| `src/tts/client.py` | API 클라이언트 (재시도, 페이지 넘김) |
| `src/tts/auth.py` | 토큰 발급·자동 갱신 (Secret Manager에 저장) |
| `src/tts/bq.py` | BigQuery 테이블 생성, MERGE로 중복 없이 저장 |
| `src/tts/sync_orders.py` | 주문 증분 수집 (`update_time` 기준) |
| `sql/orders_view.sql` | 주문 상품 단위로 펼친 분석용 뷰 |

BigQuery 테이블
- `orders_raw`: 주문 1건 = 1행, 원본 전체는 `payload`(JSON)에 저장. 상태가 바뀌면 같은 행이 갱신됩니다.
- `sync_state`: 샵별·데이터별 마지막 수집 시점

## 최초 설정

1. **GCP**
   - BigQuery API, Secret Manager API 활성화
   - 서비스 계정 생성 → 역할: `BigQuery Data Editor`, `BigQuery Job User`, `Secret Manager Secret Accessor`, `Secret Manager Secret Version Adder`
   - 시크릿 생성: `gcloud secrets create tiktok-shop-uk-tokens --replication-policy=automatic`
2. **토큰 발급 (1회)**: Partner Center에서 앱의 샵 인증 링크로 셀러 승인 → 리다이렉트 URL의 `code` 값을 받아서
   ```bash
   PYTHONPATH=src python -m tts authorize <auth_code>
   ```
   이후 토큰은 실행할 때마다 자동 갱신됩니다.
3. **GitHub 저장소 설정**
   - Secrets: `TTS_APP_KEY`, `TTS_APP_SECRET`, `GCP_SA_KEY`(서비스 계정 키 JSON)
   - Variables: `GCP_PROJECT` (선택: `BQ_DATASET`, `BQ_LOCATION`)
4. Actions → *TikTok Shop sync* → **Run workflow**로 첫 실행 (기본 최근 90일 백필)

## 로컬 실행

```bash
pip install -r requirements.txt
cp .env.example .env   # 값 채우기
set -a; source .env; set +a
PYTHONPATH=src python -m tts sync-orders
pytest
```

## 다음 단계
- 상품/재고, 정산(statements), 반품, 제휴 크리에이터 성과 수집 추가
- 구글 시트로 일별 요약 내보내기
