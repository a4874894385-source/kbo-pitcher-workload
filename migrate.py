"""
SQLite(kbo_workload.db) → Supabase(PostgreSQL) 데이터 이관

실행 (PowerShell, kbo_workload.db와 같은 폴더에서):
    pip install psycopg2-binary sqlalchemy pandas
    $env:DATABASE_URL = "Supabase Session pooler 접속 주소"
    python migrate.py

※ 비밀번호는 코드에 쓰지 않고 환경 변수(DATABASE_URL)로 전달
※ 테이블과 뷰는 schema_pg.sql로 먼저 만들어 둔 상태여야 함
"""
import os
import sqlite3

import pandas as pd
from sqlalchemy import create_engine, text

SQLITE_PATH = "kbo_workload.db"

# FK 때문에 부모 테이블부터 넣음
TABLES = ["team", "season", "player", "player_season", "game",
          "appearance", "season_stats_official", "standings_tiebreak"]

# 자동 번호(IDENTITY) 컬럼: 기존 ID를 그대로 넣었으므로 다음 번호를 최댓값 뒤로 맞춤
IDENTITY = [("player_season", "player_season_id"), ("appearance", "appearance_id")]

if "DATABASE_URL" not in os.environ:
    raise SystemExit("DATABASE_URL 환경 변수가 없음 · $env:DATABASE_URL = \"접속 주소\" 먼저 실행")
if not os.path.exists(SQLITE_PATH):
    raise SystemExit(f"{SQLITE_PATH} 파일이 없음 · migrate.py와 같은 폴더에 두고 실행")

src = sqlite3.connect(SQLITE_PATH)
eng = create_engine(os.environ["DATABASE_URL"])

with eng.begin() as con:                      # 하나라도 실패하면 전부 취소
    # 이미 데이터가 있으면 중복 키 에러가 나므로 비어 있는지 확인
    filled = [t for t in TABLES if con.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()]
    if filled:
        raise SystemExit(f"이미 데이터가 있는 테이블: {', '.join(filled)} · 비운 뒤 다시 실행")

    for t in TABLES:
        df = pd.read_sql(f"SELECT * FROM {t}", src)
        if t == "game":
            df = df.drop(columns=["stadium"], errors="ignore")   # 새 스키마에서 뺀 컬럼
        df.to_sql(t, con, if_exists="append", index=False, method="multi", chunksize=1000)
        print(f"{t}: {len(df):,}행")

    for t, c in IDENTITY:
        con.execute(text(
            f"SELECT setval(pg_get_serial_sequence('{t}', '{c}'), (SELECT MAX({c}) FROM {t}))"))

    # 확인: 뷰까지 정상 계산되는지
    n = con.execute(text("SELECT COUNT(*) FROM v_appearance_workload")).scalar()
    print(f"\n이관 완료 · v_appearance_workload {n:,}행")

src.close()
