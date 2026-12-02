"""
KBO 기록실 시즌 기록(수동 전사 CSV) → SEASON_STATS_OFFICIAL

실행: python import_official.py [CSV 경로] [DB 경로]   (같은 폴더의 back_numbers.csv도 함께 반영)
연결 규칙: 시즌 + 구단 + 선수명 → 같은 구단에 동명이인이면 경기 수(G) → 그래도 같으면 이닝
"""
import re
import sqlite3
import sys
from collections import defaultdict

import pandas as pd

CSV = sys.argv[1] if len(sys.argv) > 1 else "era_raw.csv"
DB = sys.argv[2] if len(sys.argv) > 2 else "kbo_workload.db"
COLLECTED = "2026-12-02"
TEAM_CODE = {"삼성": "SS", "KT": "KT", "KIA": "HT", "LG": "LG", "두산": "OB", "SSG": "SK",
             "롯데": "LT", "NC": "NC", "한화": "HH", "키움": "WO"}


def to_outs(ip):
    """'73 1/3' → 220, '2/3' → 2, 스프레드시트가 날짜로 바꾼 '2026.2.3' → 2/3이닝"""
    s = str(ip).strip().lstrip("'")
    m = re.fullmatch(r"\d{4}\.(\d)\.3", s)          # 날짜로 바뀐 분수 이닝 복원
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"(?:(\d+) )?([12])/3", s)
    if m:
        return int(m.group(1) or 0) * 3 + int(m.group(2))
    return int(float(s)) * 3


def num(v):
    s = str(v).strip().lstrip("'")
    return None if s in ("-", "", "nan") else float(s)


raw = pd.read_csv(CSV, dtype=str, encoding="utf-8-sig")
raw["season"] = raw["시즌"].str.lstrip("'").astype(int)
raw["team_id"] = raw["팀명"].map(TEAM_CODE)
raw["outs"] = raw["IP"].map(to_outs)
raw["G"] = raw["G"].astype(int)
for c in ["R", "ER", "W", "L", "SV", "HLD"]:
    raw[c] = raw[c].map(num).fillna(0).astype(int)
raw["ERA_num"] = raw["ERA"].map(num)
assert raw["team_id"].notna().all(), raw[raw["team_id"].isna()]["팀명"].unique()

con = sqlite3.connect(DB)
db = pd.read_sql("""
    SELECT ps.player_season_id, p.player_name, ps.team_id, ps.season_id,
           COUNT(a.appearance_id) AS games, SUM(a.outs_recorded) AS outs, SUM(a.runs_allowed) AS runs
    FROM PLAYER_SEASON ps JOIN PLAYER p USING (player_id)
    LEFT JOIN APPEARANCE a USING (player_season_id)
    GROUP BY ps.player_season_id""", con)
# 개명: 기록실은 현재 이름, 투구 데이터는 당시 이름 (경기 수 일치로 확인)
RENAMED = {"김무신": "김윤수", "최지명": "최채흥", "김태혁": "김상수", "최설우": "최영환"}

# 선수-시즌 단위 합계 (이적 선수는 여러 구단 합산: 기록실은 이적 후 구단에 시즌 전체를 표시)
db["player_id"] = pd.read_sql("SELECT player_season_id, player_id FROM PLAYER_SEASON", con) \
    .set_index("player_season_id").loc[db["player_season_id"], "player_id"].values
tot = db.groupby(["player_id", "season_id"]).agg(
    name=("player_name", "first"), games=("games", "sum"), outs=("outs", "sum"), runs=("runs", "sum"),
    teams=("team_id", lambda t: set(t))).reset_index()
by_name = defaultdict(list)
for r in tot.itertuples():
    by_name[(r.name, r.season_id)].append(r)

rows, unmatched, used = [], [], set()
for r in raw.itertuples():
    name = RENAMED.get(r.선수명, r.선수명)
    c = [x for x in by_name.get((name, r.season), []) if (x.player_id, x.season_id) not in used]
    if len(c) > 1:                                    # 동명이인: 구단 → 경기 수 → 이닝
        c = [x for x in c if r.team_id in x.teams] or c
    if len(c) > 1:
        c = [x for x in c if x.games == r.G] or c
    if len(c) > 1:
        c = sorted(c, key=lambda x: abs((x.outs or 0) - r.outs))[:1]
    if not c:
        unmatched.append(r)
        continue
    m = c[0]
    used.add((m.player_id, m.season_id))
    # 공식 기록은 시즌 합계 1건 → 기록실 구단의 선수-시즌 행에 1번만 저장 (없으면 등판이 가장 많은 구단)
    rows_ps = db[(db.player_id == m.player_id) & (db.season_id == m.season_id)]
    home = rows_ps[rows_ps.team_id == r.team_id]
    psid = int((home if len(home) else rows_ps.sort_values("games")).iloc[-1]["player_season_id"])
    rows.append((psid, r.G, r.outs, r.R, r.ER, r.ERA_num, "KBO 기록실", COLLECTED,
                 m.games, m.outs, m.runs, r.선수명 != name, len(m.teams) > 1,
                 r.W, r.L, r.SV, r.HLD))

con.execute("DELETE FROM SEASON_STATS_OFFICIAL")
con.executemany("""INSERT INTO SEASON_STATS_OFFICIAL (player_season_id, games_official, outs_official,
                   runs_official, earned_runs_official, era_official, source, collected_date,
                   wins_official, losses_official, saves_official, holds_official)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", [x[:8] + x[13:17] for x in rows])
con.commit()

# ── 검증 리포트 ──
res = pd.DataFrame(rows, columns=["psid", "G", "outs", "R", "ER", "ERA", "src", "date",
                                  "g_db", "o_db", "r_db", "renamed", "traded", "W", "L", "SV", "HLD"])
matched_ps = set(db[db.player_season_id.isin(res.psid)][["player_id", "season_id"]].itertuples(index=False))
missing = tot[[ (r.player_id, r.season_id) not in matched_ps for r in tot.itertuples()]]
print(f"붙여 넣은 기록 {len(raw)}줄 → 연결 {len(res)}줄 / 연결 실패 {len(unmatched)}줄")
for r in unmatched:
    print("   연결 실패:", r.season, r.팀명, r.선수명, f"G{r.G}")
print(f"  (개명 {int(res.renamed.sum())}건, 이적 합산 {int(res.traded.sum())}건 포함)")
print(f"DB 선수-시즌 {len(tot)}개 중 공식 기록 없음 {len(missing)}개")
for r in missing.itertuples():
    print("   공식 기록 없음:", r.season_id, r.teams, r.name, f"{r.games}경기")
print("\n[검증] 투구 데이터(Hugging Face) vs 공식 기록(KBO 기록실)")
print(f"  경기 수 일치  {int((res.G == res.g_db).sum())}/{len(res)}")
print(f"  이닝 일치     {int((res.outs == res.o_db).sum())}/{len(res)}")
print(f"  실점 일치     {int((res.R == res.r_db).sum())}/{len(res)} (리그 합계 공식 {res.R.sum():,} / 계산 {res.r_db.sum():,})")
from decimal import Decimal, ROUND_HALF_UP          # 기록실과 같은 사사오입
calc = [None if o == 0 else float((Decimal(int(er) * 27) / Decimal(int(o))).quantize(Decimal("0.01"), ROUND_HALF_UP))
        for er, o in zip(res.ER, res.outs)]
ok = pd.Series([c is not None and e is not None and abs(c - e) < 1e-9 for c, e in zip(calc, res.ERA)])
print(f"  ERA 재계산 일치 {int(ok.sum())}/{int(res.ERA.notna().sum())} (이닝 0 제외)")

# ── 동명이인 등번호 (back_numbers.csv, 선수-시즌 단위) ──
import os
if os.path.exists("back_numbers.csv"):
    bn = pd.read_csv("back_numbers.csv", dtype=str)
    n = 0
    for r in bn.itertuples():
        n += con.execute("UPDATE PLAYER_SEASON SET back_number = ? WHERE player_id = ? AND season_id = ?",
                         (r.back_number, r.player_id, int(r.season))).rowcount
    con.commit()
    print(f"\n등번호 {len(bn)}줄 → 선수-시즌 {n}개에 반영")
con.close()
