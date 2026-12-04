"""
투구 단위 데이터(kbo_pbp CSV) → KBO 투수 등판 부담 조회 DB (SQLite)

데이터 출처: slothman3878, "kbo_playbyplay" (Hugging Face, CC BY 4.0,
             revision e2cd82b064902a4d42de128de6bf9043e62c6d80)
             네이버 스포츠 문자중계 기반 비공식 데이터

실행: python build_db.py [csv 폴더] [출력 db]
"""
import glob
import sqlite3
import sys
from collections import defaultdict

import pandas as pd

CSV_DIR = sys.argv[1] if len(sys.argv) > 1 else "csv"
DB_PATH = sys.argv[2] if len(sys.argv) > 2 else "kbo_workload.db"

TEAM_NAMES = {
    "HH": "한화 이글스", "HT": "KIA 타이거즈", "LG": "LG 트윈스", "OB": "두산 베어스",
    "SS": "삼성 라이온즈", "LT": "롯데 자이언츠", "NC": "NC 다이노스", "KT": "KT 위즈",
    "SK": "SSG 랜더스", "WO": "키움 히어로즈",
}
HITS = {"single", "double", "triple", "home_run"}
NOT_AB = {"walk", "hit_by_pitch", "sac_bunt", "sac_fly", "catcher_interference"}


def load():
    files = sorted(glob.glob(f"{CSV_DIR}/*.csv*"))
    if not files:
        raise SystemExit(f"{CSV_DIR} 폴더에 CSV가 없습니다.")
    df = pd.concat([pd.read_csv(f, dtype={"batter": str, "pitcher": str, "on_1b": str,
                                          "on_2b": str, "on_3b": str, "post_on_1b": str,
                                          "post_on_2b": str, "post_on_3b": str})
                    for f in files], ignore_index=True)
    df = df.sort_values(["game_pk", "at_bat_number", "pitch_number"], kind="stable")
    # 수비 팀: 초(top) = 원정 공격 → 홈팀 수비
    df["def_team"] = df["home_team"].where(df["inning_topbot"] == "top", df["away_team"])
    return df


def charge_runs(pa):
    """책임 주자 추적: 실점을 그 주자를 내보낸 투수에게 배정.
    한 타석에서 빠진 주자 중 앞 루 주자부터 득점한 것으로 처리(근사)."""
    runs = defaultdict(int)                       # (game, pitcher) -> 실점
    for (game, inn, half), g in pa.groupby(["game_pk", "inning", "inning_topbot"], sort=False):
        state = {}                                # base -> (runner, 책임 투수)
        for r in g.itertuples(index=False):
            p = r.pitcher
            known = {run: resp for run, resp in state.values()}
            cur = []                              # 3루 → 1루 순서 (앞 주자 먼저)
            for b in (3, 2, 1):
                run = getattr(r, f"on_{b}b")
                if pd.isna(run):
                    continue
                if run in known:
                    resp = known[run]
                elif b in state:                  # 대주자 교체: 원래 주자의 책임 승계
                    resp = state[b][1]
                else:
                    resp = p
                cur.append((run, resp))
            if pd.notna(r.events):                # 타석 완료 시 타자도 주자 후보
                cur.append((r.batter, p))
            post = {getattr(r, f"post_on_{b}b") for b in (1, 2, 3)} - {None}
            post = {x for x in post if pd.notna(x)}
            missing = [c for c in cur if c[0] not in post]
            n = int(r.runs_scored)
            for i in range(n):
                resp = missing[i][1] if i < len(missing) else p
                runs[(game, resp)] += 1
            resp_of = dict(cur)
            state = {}
            for b in (1, 2, 3):
                run = getattr(r, f"post_on_{b}b")
                if pd.notna(run):
                    state[b] = (run, resp_of.get(run, p))
    return runs


def build_appearances(df):
    # 타석 단위: 타석의 마지막 투구 행 (그때 마운드의 투수가 타석 결과를 책임)
    pa = df.groupby(["game_pk", "at_bat_number"], sort=False).tail(1).copy()
    pa["outs"] = pa["post_outs"] - pa["outs_when_up"]
    pa["bf"] = pa["events"].notna()
    pa["ab"] = pa["events"].notna() & ~pa["events"].isin(NOT_AB)
    pa["h"] = pa["events"].isin(HITS)
    pa["bb"] = pa["events"].isin({"walk", "hit_by_pitch"})
    pa["so"] = pa["events"].eq("strikeout")

    keys = ["game_pk", "pitcher"]
    pitches = (df[df["pitch_number"] > 0].groupby(keys).size().rename("pitch_count"))
    first_seen = df.groupby(keys).agg(first_ab=("at_bat_number", "min"),
                                      def_team=("def_team", "first"),
                                      pitcher_name=("pitcher_name", "first"))
    stats = pa.groupby(keys).agg(outs_recorded=("outs", "sum"), batters_faced=("bf", "sum"),
                                 at_bats=("ab", "sum"), hits_allowed=("h", "sum"),
                                 walks_hbp=("bb", "sum"), strikeouts=("so", "sum"))
    app = first_seen.join(pitches).join(stats).fillna(0).reset_index()

    runs = charge_runs(pa)
    app["runs_allowed"] = [runs.get((g, p), 0) for g, p in zip(app.game_pk, app.pitcher)]

    # 선발 = 각 수비 팀에서 가장 먼저 등판한 투수
    app["order"] = app.groupby(["game_pk", "def_team"])["first_ab"].rank(method="first")
    app["appearance_type"] = app["order"].eq(1).map({True: "선발", False: "구원"})
    int_cols = ["pitch_count", "outs_recorded", "batters_faced", "at_bats",
                "hits_allowed", "walks_hbp", "strikeouts", "runs_allowed"]
    app[int_cols] = app[int_cols].astype(int)
    return app, pa


def validate(df, app):
    print("\n[검증 1] 경기별 팀 실점 합계 = 상대 팀 최종 득점")
    last = df.groupby("game_pk").tail(1).set_index("game_pk")
    team_runs = app.groupby(["game_pk", "def_team"])["runs_allowed"].sum()
    bad = 0
    for (g, t), r in team_runs.items():
        row = last.loc[g]
        final = row.post_away_score if t == row.home_team else row.post_home_score
        bad += int(r != final)
    print(f"  불일치 {bad}건 / {len(team_runs)}건")

    print("[검증 2] 경기별 팀 아웃 수 (정규 9이닝 경기는 대부분 24~27)")
    outs = app.groupby(["game_pk", "def_team"])["outs_recorded"].sum()
    print("  ", outs.describe()[["min", "50%", "max"]].to_dict())


def rows(frame):
    """numpy 정수를 파이썬 기본형으로 바꿔 SQLite에 넣기"""
    return frame.astype(object).values.tolist()


def write_db(df, app):
    con = sqlite3.connect(DB_PATH)
    con.executescript(open("schema.sql", encoding="utf-8").read())

    teams = sorted(set(df.home_team) | set(df.away_team))
    unknown = [t for t in teams if t not in TEAM_NAMES]
    if unknown:
        print("  ⚠ 이름이 없는 구단 코드:", unknown)
    con.executemany("INSERT INTO TEAM VALUES (?,?)",
                    [(t, TEAM_NAMES.get(t, t)) for t in teams])

    games = df.groupby("game_pk").first().reset_index()
    # 최종 점수: 경기 마지막 투구 후 점수 (점수는 줄지 않으므로 최댓값)
    score = df.groupby("game_pk")[["post_home_score", "post_away_score"]].max()
    games["home_score"] = games["game_pk"].map(score["post_home_score"]).astype(int)
    games["away_score"] = games["game_pk"].map(score["post_away_score"]).astype(int)
    games["season_id"] = games["game_date"].str[:4].astype(int)
    games["game_number"] = games["game_pk"].str[12].astype(int).clip(lower=1)
    con.executemany("INSERT INTO SEASON VALUES (?,?)",
                    [(int(s), int(s)) for s in sorted(games.season_id.unique())])
    con.executemany(
        "INSERT INTO GAME (game_id, game_date, season_id, home_team_id, away_team_id, game_number, "
        "home_score, away_score) VALUES (?,?,?,?,?,?,?,?)",
        rows(games[["game_pk", "game_date", "season_id", "home_team", "away_team", "game_number",
                    "home_score", "away_score"]]))
    # 동률 순위 결정 (정규시즌 기록에 없는 순위 결정전 결과, 수동 입력)
    con.executemany("INSERT INTO STANDINGS_TIEBREAK VALUES (?,?,?,?)",
                    [(2024, "KT", 5, "5위 결정전 승"), (2024, "SK", 6, "5위 결정전 패")])

    # 선수: 가장 많이 쓰인 이름
    names = (app.groupby("pitcher")["pitcher_name"]
             .agg(lambda s: s.mode().iat[0] if not s.mode().empty else None))
    con.executemany("INSERT INTO PLAYER (player_id, player_name) VALUES (?,?)",
                    [(p, n if isinstance(n, str) else p) for p, n in names.items()])

    app = app.merge(games[["game_pk", "season_id"]], on="game_pk")
    ps = app[["pitcher", "def_team", "season_id"]].drop_duplicates()
    con.executemany("INSERT INTO PLAYER_SEASON (player_id, team_id, season_id) VALUES (?,?,?)",
                    rows(ps))
    ps_map = {(p, t, s): i for i, p, t, s in con.execute(
        "SELECT player_season_id, player_id, team_id, season_id FROM PLAYER_SEASON")}
    app["player_season_id"] = [ps_map[(p, t, int(s))]
                               for p, t, s in zip(app.pitcher, app.def_team, app.season_id)]
    con.executemany(
        "INSERT INTO APPEARANCE (player_season_id, game_id, appearance_type, pitch_count, "
        "outs_recorded, batters_faced, at_bats, hits_allowed, walks_hbp, strikeouts, runs_allowed) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        rows(app[["player_season_id", "game_pk", "appearance_type", "pitch_count",
                  "outs_recorded", "batters_faced", "at_bats", "hits_allowed", "walks_hbp",
                  "strikeouts", "runs_allowed"]]))
    con.commit()
    for t in ["TEAM", "SEASON", "PLAYER", "PLAYER_SEASON", "GAME", "APPEARANCE"]:
        print(f"  {t:15s} {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>7,}행")
    con.close()


if __name__ == "__main__":
    df = load()
    print(f"투구 {len(df):,}행, 경기 {df.game_pk.nunique():,}개 읽음")
    app, pa = build_appearances(df)
    validate(df, app)
    import os
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    print(f"\n[DB 생성] {DB_PATH}")
    write_db(df, app)
