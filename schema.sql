-- =====================================================================
-- KBO 투수 등판 부담 조회 DB  (SQLite)
-- 데이터세트관리론 기말 프로젝트 / 이서연
--
-- 데이터 출처
--   [A] 경기별 등판 기록: slothman3878, "kbo_playbyplay", Hugging Face, CC BY 4.0
--       (네이버 스포츠 문자중계 기반 비공식 데이터, 투구 단위 → 등판 단위로 집계)
--   [B] 시즌 공식 기록(이닝·자책점·ERA): KBO 기록실, 수동 전사
--
-- 중간 발표 대비 변경점
--   1. SEASON 테이블 컬럼 오류(선수명) 수정 → season_id, season_year
--   2. PLAYER_SEASON의 시즌 컬럼을 season_id(FK)로 통일
--   3. APPEARANCE: earned_runs → runs_allowed (자책점은 [A]에서 산출 불가)
--      + batters_faced, walks_hbp, strikeouts 추가
--   4. 선수 ID를 [A]의 투수 ID로 사용 (동명이인 구분)
--   5. 공식 시즌 기록을 별도 테이블 SEASON_STATS_OFFICIAL로 분리 (출처 구분)
--   9. GAME에 최종 점수 추가 + V_TEAM_STANDINGS(정규시즌 순위) + STANDINGS_TIEBREAK
--      (팀 승패는 투수 개인 승패 합계가 아니라 경기 결과로 계산: 이적 투수 기록 쏠림 방지)
--   8. SEASON_STATS_OFFICIAL에 승·패·세이브·홀드 추가 (기록실 수동 전사, 팀 성적 합계용)
--   7. PLAYER_SEASON.back_number: 같은 구단·시즌 동명이인 구분용 등번호 (KBO 선수 조회, 수동 입력)
--   6. 혹사지수 가중치: 연속 등판일수 → 최근 7일 등판일수 (선발 등판은 1)
--      실데이터 적용 결과 기존 방식은 불펜 평균 가중치가 ×1.25에 그쳐 연투 부담이 드러나지 않음
-- =====================================================================

PRAGMA foreign_keys = ON;

-- 1. 구단 ------------------------------------------------------------
CREATE TABLE TEAM (
    team_id     VARCHAR(10) PRIMARY KEY,          -- 예: HAN
    team_name   VARCHAR(30) NOT NULL UNIQUE       -- 예: 한화 이글스
);

-- 2. 선수 ------------------------------------------------------------
CREATE TABLE PLAYER (
    player_id       VARCHAR(20) PRIMARY KEY,      -- [A]의 pitcher ID
    player_name     VARCHAR(30) NOT NULL,
    throwing_hand   VARCHAR(10),                  -- 좌투/우투 ([A]에 없음, 선택 입력)
    birth_date      DATE
);

-- 3. 시즌 ------------------------------------------------------------
CREATE TABLE SEASON (
    season_id   INTEGER PRIMARY KEY,              -- 2023
    season_year INTEGER NOT NULL UNIQUE
);

-- 4. 선수 시즌 (선수의 시즌별 소속) ----------------------------------
CREATE TABLE PLAYER_SEASON (
    player_season_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id        VARCHAR(20) NOT NULL REFERENCES PLAYER(player_id),
    team_id          VARCHAR(10) NOT NULL REFERENCES TEAM(team_id),
    season_id        INTEGER     NOT NULL REFERENCES SEASON(season_id),
    back_number      VARCHAR(5),                 -- 등번호 (동명이인 구분용, 수동 입력)
    UNIQUE (player_id, team_id, season_id)       -- 시즌 중 이적 시 행이 2개
);

-- 5. 경기 ------------------------------------------------------------
CREATE TABLE GAME (
    game_id       VARCHAR(30) PRIMARY KEY,        -- [A]의 game_pk
    game_date     DATE        NOT NULL,
    season_id     INTEGER     NOT NULL REFERENCES SEASON(season_id),
    home_team_id  VARCHAR(10) NOT NULL REFERENCES TEAM(team_id),
    away_team_id  VARCHAR(10) NOT NULL REFERENCES TEAM(team_id),
    stadium       VARCHAR(10),                    -- [A]에 없음, 선택 입력
    game_number   INTEGER     NOT NULL DEFAULT 1, -- 더블헤더 차수
    home_score    INTEGER,                        -- 최종 점수 ([A] 마지막 투구 후 점수)
    away_score    INTEGER,
    CHECK (home_team_id <> away_team_id)
);

-- 6. 등판 기록 (경기 1개 × 투수 1명 = 1행) ---------------------------
CREATE TABLE APPEARANCE (
    appearance_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    player_season_id INTEGER     NOT NULL REFERENCES PLAYER_SEASON(player_season_id),
    game_id          VARCHAR(30) NOT NULL REFERENCES GAME(game_id),
    appearance_type  VARCHAR(10) NOT NULL CHECK (appearance_type IN ('선발', '구원')),
    pitch_count      INTEGER     NOT NULL CHECK (pitch_count >= 0),
    outs_recorded    INTEGER     NOT NULL CHECK (outs_recorded >= 0),   -- 1이닝 = 3아웃
    batters_faced    INTEGER     NOT NULL CHECK (batters_faced >= 0),
    at_bats          INTEGER     NOT NULL CHECK (at_bats >= 0),
    hits_allowed     INTEGER     NOT NULL CHECK (hits_allowed >= 0),
    walks_hbp        INTEGER     NOT NULL DEFAULT 0,                    -- 볼넷 + 몸에 맞는 공
    strikeouts       INTEGER     NOT NULL DEFAULT 0,
    runs_allowed     INTEGER     NOT NULL CHECK (runs_allowed >= 0),    -- 책임 주자 기준 실점
    UNIQUE (player_season_id, game_id)
);

-- 7. 공식 시즌 기록 (KBO 기록실 수동 전사) ---------------------------
CREATE TABLE SEASON_STATS_OFFICIAL (
    player_season_id      INTEGER PRIMARY KEY REFERENCES PLAYER_SEASON(player_season_id),
    games_official        INTEGER,
    outs_official         INTEGER NOT NULL,     -- 기록실 IP를 아웃 수로 변환 (예: 73 1/3 → 220)
    runs_official         INTEGER,
    earned_runs_official  INTEGER NOT NULL,
    era_official          REAL,                 -- 기록실 표기값 그대로 (검증용)
    wins_official         INTEGER,              -- 승 (W)
    losses_official       INTEGER,              -- 패 (L)
    saves_official        INTEGER,              -- 세이브 (SV)
    holds_official        INTEGER,              -- 홀드 (HLD)
    source                VARCHAR(30) NOT NULL DEFAULT 'KBO 기록실',
    collected_date        DATE NOT NULL
);

-- 8. 순위 결정전 (승률 동률일 때 최종 순위, 정규시즌 경기 기록에 없음 → 수동 입력) --
CREATE TABLE STANDINGS_TIEBREAK (
    season_id   INTEGER     NOT NULL REFERENCES SEASON(season_id),
    team_id     VARCHAR(10) NOT NULL REFERENCES TEAM(team_id),
    final_rank  INTEGER     NOT NULL,
    note        VARCHAR(30),
    PRIMARY KEY (season_id, team_id)
);

CREATE INDEX idx_game_date        ON GAME(game_date);
CREATE INDEX idx_app_game         ON APPEARANCE(game_id);
CREATE INDEX idx_app_player_season ON APPEARANCE(player_season_id);

-- =====================================================================
-- 조회용 뷰 (계산 값은 저장하지 않고 조회 시 계산)
-- =====================================================================

-- V1. 등판 상세: 휴식일수, 연속 등판일수, 최근 7일 등판일수, 등판별 혹사지수
--     혹사지수 = 투구 수 × 최근 7일(당일 포함) 등판일수   ※ 선발 등판은 가중치 1
--     - 7일 창: 월요일 휴식 포함 '경기 1주일치'를 항상 같은 기준으로 봄
--     - 선발은 정상 로테이션(5~6일 간격) 등판이 가중되지 않도록 1로 고정
--     - 더블헤더는 하루로 셈
--     (기존 '연속 등판일수' 방식은 연투 횟수 집계에만 사용)
CREATE VIEW V_APPEARANCE_WORKLOAD AS
WITH base AS (
    SELECT a.*, g.game_date, g.season_id, ps.player_id, ps.team_id
    FROM APPEARANCE a
    JOIN GAME g           ON g.game_id = a.game_id
    JOIN PLAYER_SEASON ps ON ps.player_season_id = a.player_season_id
),
days AS (                       -- 선수별 등판 '날짜' (더블헤더는 하루로 계산)
    SELECT DISTINCT player_id, season_id, game_date FROM base
),
days_num AS (                   -- 시즌 단위로 계산 (시즌 첫 등판의 휴식일수는 NULL)
    SELECT player_id, season_id, game_date,
           LAG(game_date) OVER (PARTITION BY player_id, season_id ORDER BY game_date) AS prev_date,
           julianday(game_date)
             - ROW_NUMBER() OVER (PARTITION BY player_id, season_id ORDER BY game_date) AS grp
    FROM days
),
streak AS (
    SELECT player_id, game_date,
           CAST(julianday(game_date) - julianday(prev_date) - 1 AS INTEGER) AS rest_days,
           ROW_NUMBER() OVER (PARTITION BY player_id, season_id, grp ORDER BY game_date) AS consecutive_days,
           COUNT(*) OVER (PARTITION BY player_id, season_id ORDER BY julianday(game_date)
                          RANGE BETWEEN 6 PRECEDING AND CURRENT ROW) AS days_last7
    FROM days_num
)
SELECT b.appearance_id, b.player_season_id, b.player_id, b.team_id, b.season_id,
       b.game_id, b.game_date, b.appearance_type,
       b.pitch_count, b.outs_recorded, b.batters_faced, b.at_bats,
       b.hits_allowed, b.walks_hbp, b.strikeouts, b.runs_allowed,
       s.rest_days,                               -- 첫 등판이면 NULL
       s.consecutive_days,                        -- 1 = 휴식 후 첫 등판
       s.days_last7,                              -- 최근 7일(당일 포함) 등판일수
       CASE WHEN b.appearance_type = '선발' THEN 1 ELSE s.days_last7 END AS workload_weight,
       b.pitch_count *
         CASE WHEN b.appearance_type = '선발' THEN 1 ELSE s.days_last7 END AS workload_index
FROM base b
JOIN streak s ON s.player_id = b.player_id AND s.game_date = b.game_date;

-- V2. 선수 시즌 요약: 혹사지수 합계, 연투 횟수, RA9, 피안타율 + 공식 ERA
CREATE VIEW V_PLAYER_SEASON_SUMMARY AS
SELECT w.player_season_id, w.player_id, p.player_name, ps.back_number, w.team_id, t.team_name, w.season_id,
       COUNT(*)                                            AS games,
       SUM(w.appearance_type = '선발')                     AS starts,
       SUM(w.pitch_count)                                  AS pitches,
       ROUND(AVG(w.pitch_count), 1)                        AS avg_pitches,
       SUM(w.outs_recorded)                                AS outs,
       (SUM(w.outs_recorded) / 3) ||
         CASE SUM(w.outs_recorded) % 3 WHEN 0 THEN '' ELSE ' ' || (SUM(w.outs_recorded) % 3) || '/3' END
                                                           AS innings_text,
       -- 연투 횟수는 '날짜' 기준 (더블헤더 두 경기는 1번으로 셈)
       COUNT(DISTINCT CASE WHEN w.consecutive_days = 2  THEN w.game_date END) AS back_to_back,  -- 2연투
       COUNT(DISTINCT CASE WHEN w.consecutive_days >= 3 THEN w.game_date END) AS three_plus,    -- 3연투 이상째
       SUM(w.workload_index)                               AS season_workload,
       ROUND(SUM(w.runs_allowed) * 27.0 / NULLIF(SUM(w.outs_recorded), 0), 2) AS ra9,
       ROUND(SUM(w.hits_allowed) * 1.0 / NULLIF(SUM(w.at_bats), 0), 3)        AS opp_avg,
       o.era_official                                      AS era_official  -- 기록실 표기값 (시즌 합계)
FROM V_APPEARANCE_WORKLOAD w
JOIN PLAYER p ON p.player_id = w.player_id
JOIN TEAM t   ON t.team_id   = w.team_id
JOIN PLAYER_SEASON ps ON ps.player_season_id = w.player_season_id
LEFT JOIN SEASON_STATS_OFFICIAL o ON o.player_season_id = w.player_season_id
GROUP BY w.player_season_id;

-- V3. 혹사지수 단계 (시즌 내 상·중·하위 1/3)
CREATE VIEW V_WORKLOAD_LEVEL AS
SELECT s.*,
       CASE NTILE(3) OVER (PARTITION BY season_id ORDER BY season_workload)
            WHEN 1 THEN '낮음' WHEN 2 THEN '보통' ELSE '높음' END AS workload_level
FROM V_PLAYER_SEASON_SUMMARY s;

-- V4. 팀별 시즌 부담
CREATE VIEW V_TEAM_SEASON_SUMMARY AS
SELECT team_id, team_name, season_id,
       COUNT(*)              AS pitchers_used,
       SUM(pitches)          AS pitches,
       SUM(season_workload)  AS team_workload,
       SUM(back_to_back)     AS back_to_back,
       SUM(three_plus)       AS three_plus,
       ROUND(SUM(season_workload) * 1.0 / COUNT(*), 1) AS workload_per_pitcher
FROM V_PLAYER_SEASON_SUMMARY
GROUP BY team_id, season_id;

-- V5. 정규시즌 순위: 경기 최종 점수로 팀별 승·무·패 → 승률(무승부 제외) 순
--     승률이 같으면 STANDINGS_TIEBREAK의 결정전 결과로 순위 확정
CREATE VIEW V_TEAM_STANDINGS AS
WITH res AS (
    SELECT season_id, home_team_id AS team_id,
           home_score > away_score AS w, home_score < away_score AS l, home_score = away_score AS d
    FROM GAME
    UNION ALL
    SELECT season_id, away_team_id,
           away_score > home_score, away_score < home_score, away_score = home_score
    FROM GAME
),
rec AS (
    SELECT r.season_id, r.team_id, t.team_name,
           COUNT(*) AS games, SUM(w) AS wins, SUM(d) AS draws, SUM(l) AS losses,
           ROUND(SUM(w) * 1.0 / NULLIF(SUM(w) + SUM(l), 0), 3) AS win_pct
    FROM res r JOIN TEAM t USING (team_id)
    GROUP BY r.season_id, r.team_id
)
SELECT rec.*,
       COALESCE(tb.final_rank,
                RANK() OVER (PARTITION BY rec.season_id ORDER BY rec.win_pct DESC)) AS final_rank,
       tb.note AS rank_note
FROM rec LEFT JOIN STANDINGS_TIEBREAK tb USING (season_id, team_id);
