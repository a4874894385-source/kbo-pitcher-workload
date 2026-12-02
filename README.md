# REDLINE PITCHER · 레드라인 피처 — KBO 투수 등판 부담 추적 DB

## 실행
    pip install -r requirements.txt
    streamlit run app.py        # app.py, kbo_workload.db, logos/ 가 같은 폴더에 있어야 함

## 폴더 구성
| 파일 | 역할 |
|---|---|
| app.py | 웹 화면 (Streamlit) |
| kbo_workload.db | 완성된 SQLite DB (등번호·공식 ERA 포함) |
| schema.sql | 테이블·뷰 정의 (혹사지수 계산 뷰 포함) |
| build_db.py | Hugging Face CSV → DB 생성 |
| import_official.py | 공식 ERA(era_raw.csv)·등번호(back_numbers.csv) 입력 + 검증 리포트 |
| parquet_to_csv.py | 원본 parquet → CSV 변환 |
| era_raw.csv / back_numbers.csv | KBO 기록실 수동 전사 자료 |
| logos/ | 구단 로고 (HH.png 처럼 구단 코드로 저장) |

## DB를 처음부터 다시 만들 때
    python build_db.py csv kbo_workload.db
    python import_official.py era_raw.csv kbo_workload.db     (back_numbers.csv 도 같은 폴더에서 자동으로 읽음)

## 데이터 출처
- slothman3878, "kbo_playbyplay", Hugging Face, CC BY 4.0 (네이버 스포츠 문자중계 기반 비공식 데이터)
- ERA·등번호: KBO 기록실 수동 전사
