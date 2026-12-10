# 피치로드 (PITCH LOAD) · KBO 투수 등판 부담 추적 DB

2026-2학기 데이터세트관리론 기말 프로젝트 · 기록관리학과 202650844 이서연

KBO 투수의 경기별 등판 기록을 저장하고, **혹사지수**로 개인·팀의 등판 부담을 조회·관리하는 데이터베이스입니다.
평균자책점(ERA) 같은 결과 기록에는 드러나지 않는 잦은 등판과 연투 부담을 기록 지표로 만듭니다.

- **시연 사이트:** https://zpwrbfikmalcjsxzmmfappk.streamlit.app/
- **DB 서버:** Supabase (PostgreSQL)
- **관리 대상:** 2023–2026 정규시즌 KBO 10개 구단 · 투수 522명 · 2,880경기 · 등판 28,035건

---

## 기말 발표 이후 변경 사항

기말 발표 피드백("실시간으로 조회하고 관리할 수 있어야 함")을 반영해 데이터베이스를 다시 구현했습니다.

| 구분 | 기말 발표 | 변경 후 |
|---|---|---|
| 저장 위치 | SQLite 파일 (`kbo_workload.db`) | Supabase PostgreSQL 서버 |
| 접속 | 노트북에서 실행할 때만 | 웹 주소로 어디서나 (Streamlit Cloud) |
| 기능 | 조회만 가능 | 조회 + 경기·등판 기록 추가·삭제 |
| 데이터 변경 | 스크립트로 DB 파일을 다시 생성 | 저장 즉시 모든 화면에 반영 |

---

## 시스템 구성

```
사용자 (브라우저)
   │  조회 · 입력
   ▼
웹 앱 (Streamlit Cloud · app.py)
   │  SELECT · INSERT · DELETE
   ▼
DB 서버 (Supabase PostgreSQL · 테이블 8개 + 뷰 5개)
```

- **조회:** 혹사지수 같은 계산 값은 테이블에 저장하지 않고, 조회할 때마다 뷰에서 계산합니다.
- **추가·삭제:** 트랜잭션으로 처리하고, 저장 후 조회 캐시를 비워 모든 화면이 바뀐 데이터로 다시 계산됩니다.

---

## 혹사지수

```
등판별 혹사지수 = 투구 수 × 최근 7일(당일 포함) 등판일수
시즌 혹사지수   = 등판별 혹사지수의 시즌 합계
```

- 선발 등판은 가중치 1로 고정합니다. 정상 로테이션 등판은 부담으로 보지 않습니다.
- 더블헤더는 하루로 계산합니다.
- **평균 가중치** = 혹사지수 ÷ 투구 수 (연투로 몰아 던진 정도, ×1.0 = 연투 없음)
- **단계** = 시즌 혹사지수 기준 상·중·하위 ⅓ (높음 · 보통 · 낮음)
- '높음' 단계가 의학적인 부상 위험을 뜻하지는 않습니다.

---

## 데이터베이스 구조

### 테이블 (8개)

| 테이블 | 내용 | 키 |
|---|---|---|
| `TEAM` | 구단 | PK team_id |
| `PLAYER` | 선수 | PK player_id |
| `SEASON` | 시즌 | PK season_id |
| `PLAYER_SEASON` | 선수의 시즌별 소속 (이적 시 행 2개), 등번호 | PK player_season_id · FK player, team, season |
| `GAME` | 경기 (날짜, 홈·원정, 더블헤더 차수, 최종 점수) | PK game_id · FK season, team |
| `APPEARANCE` | 등판 기록 (경기 1개 × 투수 1명 = 1행) | PK appearance_id · FK player_season, game · UNIQUE(선수 시즌, 경기) |
| `SEASON_STATS_OFFICIAL` | KBO 기록실 공식 기록 (ERA, 승·패·홀드·세이브) | PK·FK player_season_id |
| `STANDINGS_TIEBREAK` | 승률 동률 시 순위 결정전 결과 | PK (season_id, team_id) |

### 뷰 (5개, 조회 시 계산)

| 뷰 | 내용 |
|---|---|
| `V_APPEARANCE_WORKLOAD` | 등판별 휴식일수, 연속 등판일수, 최근 7일 등판일수, 혹사지수 |
| `V_PLAYER_SEASON_SUMMARY` | 선수 시즌 합계 (혹사지수, 연투 횟수, 피안타율, 공식 ERA) |
| `V_WORKLOAD_LEVEL` | 시즌 내 혹사지수 단계 |
| `V_TEAM_SEASON_SUMMARY` | 구단별 등판 부담 |
| `V_TEAM_STANDINGS` | 경기 최종 점수로 계산한 승·무·패와 순위 |

### 무결성 제약

| 제약 | 막는 상황 |
|---|---|
| UNIQUE | 같은 투수가 같은 경기에 두 번 등판 |
| CHECK | 투구 수·아웃 수 등 음수, 홈·원정이 같은 팀 |
| FOREIGN KEY | 존재하지 않는 경기·선수 참조 |
| NOT NULL | 필수 값 누락 |

제약으로 표현하기 어려운 논리 오류(피안타 > 타수 등)는 앱에서 저장 전에 검사합니다.

---

## 웹 화면 (app.py)

1. **구단별 투수 현황:** 팀 성적, 구단 내 혹사지수 1위, 투수 목록
2. **투수 혹사지수:** 리그 순위, 불펜 부담 팀 순위, 투수별 등판 일지
3. **시즌별 성적 비교:** 한 투수의 시즌별 혹사지수와 ERA 흐름
4. **팀별 혹사지수 비교:** 경기당 불펜 혹사지수, 단계별 투구 비중
5. **두 투수 비교:** 성적과 등판 부담을 나란히 비교
6. **데이터 관리 (신규):**
   - 새 경기(날짜·상대·홈/원정)를 입력하거나 기존 경기를 골라 등판 기록 추가
     → `SEASON → GAME → PLAYER_SEASON → APPEARANCE` 순서로 하나의 트랜잭션에서 저장 (없는 시즌·경기·소속은 자동 생성)
   - 등판 기록 삭제 (기본키로 1건)
   - 변경 전후 혹사지수·순위 표시, 되돌리기

---

## 파일 구성

| 파일 | 역할 |
|---|---|
| `app.py` | 웹 앱 (Streamlit) |
| `schema_pg.sql` | **현재 DB 스키마** · PostgreSQL 테이블 8개 + 뷰 5개 |
| `migrate.py` | SQLite(`kbo_workload.db`) → Supabase 데이터 이관 |
| `requirements.txt` | 필요한 패키지 |
| `run.bat` | Windows 로컬 실행 |
| `secrets.toml.example` | DB 접속 정보 예시 (실제 파일은 업로드하지 않음) |
| `kbo_workload.db` | 원본 데이터 (이관에 사용한 SQLite DB) |
| `schema.sql` | 처음 설계한 SQLite 스키마 (변경 전 비교용) |
| `parquet_to_csv.py` | 공개 투구 데이터(parquet) → CSV 변환 |
| `build_db.py` | 투구 단위 데이터 → 등판 단위로 집계해 SQLite DB 생성 |
| `import_official.py` | KBO 기록실 공식 기록(`era_raw.csv`)·등번호(`back_numbers.csv`) 반영 |
| `logos/` | 구단 로고 |

---

## 실행 방법

Python 3.10 이상이 필요합니다. (Python 3.9.7에서는 최신 Streamlit이 설치되지 않습니다.)

### 1. DB 서버 준비 (처음 한 번)

1. Supabase에서 프로젝트를 만듭니다.
2. SQL Editor에서 `schema_pg.sql`을 실행해 테이블과 뷰를 만듭니다.
3. Connect → Direct → **Session pooler** 주소를 복사합니다.

### 2. 데이터 이관 (처음 한 번)

```powershell
pip install -r requirements.txt
$env:DATABASE_URL = "postgresql://postgres.<프로젝트ID>:<비밀번호>@<호스트>.pooler.supabase.com:5432/postgres"
python migrate.py
```

### 3. 앱 실행

`.streamlit/secrets.toml` 파일을 만들고 접속 주소를 넣습니다. (`secrets.toml.example` 참고)

```toml
DATABASE_URL = "postgresql://postgres.<프로젝트ID>:<비밀번호>@<호스트>.pooler.supabase.com:5432/postgres"
```

```powershell
python -m streamlit run app.py
```

Streamlit Cloud에 배포할 때는 같은 내용을 앱 설정의 **Secrets**에 넣습니다.

> `secrets.toml`에는 DB 비밀번호가 들어 있으므로 GitHub에 올리지 않습니다. (`.gitignore`에 등록)

---

## 데이터 출처와 검증

- **경기별 등판 기록:** slothman3878, "kbo_playbyplay", Hugging Face, CC BY 4.0
  (revision e2cd82b · 네이버 스포츠 문자중계 기반 비공식 데이터) → 투구 단위를 등판 단위로 가공
- **시즌 공식 기록 (ERA, 승·패·홀드·세이브):** KBO 기록실 수동 전사 (기록실 이용약관상 자동 수집 금지)

두 출처를 별도 테이블에 보관하고 교차 검증했습니다.

- 자책점·이닝으로 다시 계산한 ERA가 기록실 표기와 일치
- 투구 데이터로 추적한 리그 실점 합계와 공식 실점 합계 일치
- PostgreSQL 이관 후 등판 기록 28,035건과 뷰 계산 결과 28,035행 일치

## 한계

- 비공식 투구 데이터라 KBO 공식 투구 수와 일부 차이가 있을 수 있습니다.
- 2023–2026 4시즌만 다루며, 선발 투수의 이닝 부담과 부상 기록은 반영하지 않았습니다.
