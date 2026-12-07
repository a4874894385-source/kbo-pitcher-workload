-- 뷰 다시 만들기 (테이블·데이터는 그대로 두고 뷰만 생성)
-- MySQL 8.0 / MariaDB 10.2 이상 공용
USE kbo_workload;
DROP VIEW IF EXISTS V_TEAM_STANDINGS, V_TEAM_SEASON_SUMMARY, V_WORKLOAD_LEVEL, V_PLAYER_SEASON_SUMMARY, V_APPEARANCE_WORKLOAD;

-- =====================================================================
-- 조회용 뷰 (계산 값은 저장하지 않고 조회 시 계산)
-- =====================================================================

-- V1. 등판 상세: 휴식일수, 연속 등판일수, 최근 7일 등판일수, 등판별 혹사지수
--     혹사지수 = 투구 수 × 최근 7일(당일 포함) 등판일수   ※ 선발 등판은 가중치 1
CREATE VIEW V_APPEARANCE_WORKLOAD AS
SELECT b.appearance_id, b.player_season_id, b.player_id, b.team_id, b.season_id,
       b.game_id, b.game_date, b.appearance_type,
       b.pitch_count, b.outs_recorded, b.batters_faced, b.at_bats,
       b.hits_allowed, b.walks_hbp, b.strikeouts, b.runs_allowed,
       s.rest_days, s.consecutive_days, s.days_last7,
       CASE WHEN b.appearance_type = '선발' THEN 1 ELSE s.days_last7 END AS workload_weight,
       b.pitch_count *
         CASE WHEN b.appearance_type = '선발' THEN 1 ELSE s.days_last7 END AS workload_index
FROM (
    SELECT a.*, g.game_date, g.season_id, ps.player_id, ps.team_id
    FROM APPEARANCE a
    JOIN GAME g           ON g.game_id = a.game_id
    JOIN PLAYER_SEASON ps ON ps.player_season_id = a.player_season_id
) b
JOIN (
    SELECT player_id, game_date,
           DATEDIFF(game_date, prev_date) - 1 AS rest_days,
           ROW_NUMBER() OVER (PARTITION BY player_id, season_id, grp ORDER BY game_date) AS consecutive_days,
           COUNT(*) OVER (PARTITION BY player_id, season_id ORDER BY day_no
                          RANGE BETWEEN 6 PRECEDING AND CURRENT ROW) AS days_last7
    FROM (
        SELECT player_id, season_id, game_date, TO_DAYS(game_date) AS day_no,
               LAG(game_date) OVER (PARTITION BY player_id, season_id ORDER BY game_date) AS prev_date,
               TO_DAYS(game_date)
                 - ROW_NUMBER() OVER (PARTITION BY player_id, season_id ORDER BY game_date) AS grp
        FROM (
            SELECT DISTINCT ps.player_id, g.season_id, g.game_date
            FROM APPEARANCE a
            JOIN GAME g           ON g.game_id = a.game_id
            JOIN PLAYER_SEASON ps ON ps.player_season_id = a.player_season_id
        ) days
    ) days_num
) s ON s.player_id = b.player_id AND s.game_date = b.game_date;

-- V2. 선수 시즌 요약
CREATE VIEW V_PLAYER_SEASON_SUMMARY AS
SELECT w.player_season_id, w.player_id, p.player_name, ps.back_number, w.team_id, t.team_name, w.season_id,
       COUNT(*)                                       AS games,
       SUM(w.appearance_type = '선발')                AS starts,
       SUM(w.pitch_count)                             AS pitches,
       ROUND(AVG(w.pitch_count), 1)                   AS avg_pitches,
       SUM(w.outs_recorded)                           AS outs,
       CONCAT(SUM(w.outs_recorded) DIV 3,
              CASE SUM(w.outs_recorded) % 3 WHEN 0 THEN ''
                   ELSE CONCAT(' ', SUM(w.outs_recorded) % 3, '/3') END) AS innings_text,
       COUNT(DISTINCT CASE WHEN w.consecutive_days = 2  THEN w.game_date END) AS back_to_back,
       COUNT(DISTINCT CASE WHEN w.consecutive_days >= 3 THEN w.game_date END) AS three_plus,
       SUM(w.workload_index)                          AS season_workload,
       ROUND(SUM(w.runs_allowed) * 27.0 / NULLIF(SUM(w.outs_recorded), 0), 2) AS ra9,
       ROUND(SUM(w.hits_allowed) * 1.0 / NULLIF(SUM(w.at_bats), 0), 3)        AS opp_avg,
       o.era_official                                 AS era_official
FROM V_APPEARANCE_WORKLOAD w
JOIN PLAYER p ON p.player_id = w.player_id
JOIN TEAM t   ON t.team_id   = w.team_id
JOIN PLAYER_SEASON ps ON ps.player_season_id = w.player_season_id
LEFT JOIN SEASON_STATS_OFFICIAL o ON o.player_season_id = w.player_season_id
GROUP BY w.player_season_id, w.player_id, p.player_name, ps.back_number,
         w.team_id, t.team_name, w.season_id, o.era_official;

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
GROUP BY team_id, team_name, season_id;

-- V5. 정규시즌 순위 (경기 최종 점수 → 승·무·패 → 승률, 동률은 STANDINGS_TIEBREAK)
CREATE VIEW V_TEAM_STANDINGS AS
SELECT rec.*,
       COALESCE(tb.final_rank,
                RANK() OVER (PARTITION BY rec.season_id ORDER BY rec.win_pct DESC)) AS final_rank,
       tb.note AS rank_note
FROM (
    SELECT r.season_id, r.team_id, t.team_name,
           COUNT(*) AS games, SUM(r.w) AS wins, SUM(r.d) AS draws, SUM(r.l) AS losses,
           ROUND(SUM(r.w) * 1.0 / NULLIF(SUM(r.w) + SUM(r.l), 0), 3) AS win_pct
    FROM (
        SELECT season_id, home_team_id AS team_id,
               home_score > away_score AS w, home_score < away_score AS l, home_score = away_score AS d
        FROM GAME
        UNION ALL
        SELECT season_id, away_team_id,
               away_score > home_score, away_score < home_score, away_score = home_score
        FROM GAME
    ) r JOIN TEAM t ON t.team_id = r.team_id
    GROUP BY r.season_id, r.team_id, t.team_name
) rec
LEFT JOIN STANDINGS_TIEBREAK tb
  ON tb.season_id = rec.season_id AND tb.team_id = rec.team_id;

-- 확인: 2026 혹사지수 상위 10명 (1위 스기모토 3,756)
SELECT player_name, team_name, season_workload, workload_level
FROM V_WORKLOAD_LEVEL WHERE season_id = 2026 ORDER BY season_workload DESC LIMIT 10;
