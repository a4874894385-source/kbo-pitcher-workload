"""
Parquet → CSV 변환 (필요한 열만, 압축 저장)

준비:  pip install pandas pyarrow
실행:  parquet 파일 4개와 이 스크립트를 같은 폴더에 두고
       python parquet_to_csv.py
결과:  kbo_pbp_2023.csv.gz ~ kbo_pbp_2026.csv.gz (각 수 MB) → Claude에게 업로드
"""
import glob
import pandas as pd

COLS = [
    "game_pk", "game_date", "home_team", "away_team",
    "inning", "inning_topbot", "at_bat_number", "pitch_number",
    "batter", "pitcher", "pitcher_name",
    "outs_when_up", "on_1b", "on_2b", "on_3b",
    "home_score", "away_score",
    "events", "post_outs", "runs_scored",
    "post_on_1b", "post_on_2b", "post_on_3b",
    "post_home_score", "post_away_score",
]

files = sorted(glob.glob("*kbo_pbp_20*.parquet"))
if not files:
    raise SystemExit("parquet 파일을 찾지 못했어요. 스크립트와 같은 폴더에 두세요.")

for f in files:
    year = f.split("kbo_pbp_")[1][:4]
    df = pd.read_parquet(f, columns=COLS)
    out = f"kbo_pbp_{year}.csv.gz"
    df.to_csv(out, index=False, compression="gzip")
    print(f"{f} → {out}  ({len(df):,}행, 경기 {df.game_pk.nunique()}개)")

print("완료! .csv.gz 파일 4개를 올려 주세요.")
