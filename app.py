"""
KBO 투수 등판 부담 조회 DB — 웹 화면 (Streamlit)

DB: Supabase(PostgreSQL) 서버에 실시간 연결 (조회 시마다 뷰에서 계산)
설치: py -3.12 -m pip install streamlit altair pandas sqlalchemy "psycopg[binary]"
실행: py -3.12 -m streamlit run app.py
접속 정보: .streamlit/secrets.toml 의 DATABASE_URL (비밀번호 포함 → 제출·공유 금지)
"""
import base64
import inspect
from datetime import date
from decimal import Decimal
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine

SOURCE = ("데이터: slothman3878, “kbo_playbyplay”, Hugging Face, CC BY 4.0 "
          "(rev. e2cd82b, 네이버 스포츠 문자중계 기반 비공식 데이터) — 등판 단위로 가공 · "
          "ERA: KBO 기록실 기록 수동 전사")
LEVEL_ICON = {"높음": "🔴 높음", "보통": "🟡 보통", "낮음": "🟢 낮음"}
LEVEL_BG = {"🔴 높음": "#fde2e1", "🟡 보통": "#fff4cc", "🟢 낮음": "#e3f4e1"}
LEVEL_FG = {"🔴 높음": "#d62828", "🟡 보통": "#c98a00", "🟢 낮음": "#2e8b3e"}   # 단계별 진한 색 (글자·막대)
TEAM_COLOR = {   # 구단 대표색
    "한화 이글스": "#FC4E00", "KIA 타이거즈": "#EA0029", "LG 트윈스": "#C30452",
    "두산 베어스": "#221E5C", "삼성 라이온즈": "#074CA1", "롯데 자이언츠": "#17488F",
    "NC 다이노스": "#315288", "KT 위즈": "#000000", "SSG 랜더스": "#CE0E2D",
    "키움 히어로즈": "#570514",
}
TEAM_SCALE = alt.Scale(domain=list(TEAM_COLOR), range=list(TEAM_COLOR.values()))
TEAM_SHORT = {t: t.split()[0] for t in TEAM_COLOR}          # 'KIA 타이거즈' → 'KIA'
SHORT_SCALE = alt.Scale(domain=list(TEAM_SHORT.values()), range=list(TEAM_COLOR.values()))
WEIGHT_COLORS = ["#fde0c5", "#fbb47a", "#f7883e", "#e85d1c", "#c23b0c", "#8f2405", "#5e1602"]


# ── 차트 공통 스타일: x축 글자는 가로, 연한 가로 격자만, 테두리 없음 ──
def ax_x(field, **kw):
    return alt.X(field, title=None, axis=alt.Axis(
        labelAngle=0, labelFontSize=12, labelColor="#555", labelPadding=6,
        domainColor="#ddd", ticks=False, grid=False, **kw.pop("axis", {})), **kw)


def ax_y(field, title=None, **kw):
    return alt.Y(field, title=title, axis=alt.Axis(
        labelFontSize=11, labelColor="#999", titleColor="#999", titleFontWeight="normal",
        grid=True, gridColor="#f1f1f1", domain=False, ticks=False, tickCount=5), **kw)


def show(target, chart, height=300):
    target.altair_chart(chart.properties(height=height).configure_view(strokeWidth=0)
                        .configure_legend(labelFontSize=12, titleFontSize=12, symbolSize=120))

st.set_page_config(page_title="PITCH LOAD · 피치로드", page_icon="⚾", layout="wide")

@st.cache_resource                      # 서버 연결은 앱 전체에서 1번만 만들어 재사용
def engine():
    return create_engine(st.secrets["DATABASE_URL"], pool_pre_ping=True)


def q(sql, params=()):
    return _q(sql, tuple(params))


@st.cache_data(ttl=10)                  # 같은 조회는 10초 동안 저장해 두고 재사용
def _q(sql, params):
    with engine().connect() as con:
        # SQLite의 ? 자리표시자 → PostgreSQL(psycopg)의 %s
        df = pd.read_sql_query(sql.replace("?", "%s"), con, params=params)
    # PostgreSQL의 NUMERIC(ROUND·SUM 결과)은 Decimal로 옴 → 계산·차트용 실수로 변환
    for c in df.columns:
        if df[c].dtype == object and df[c].map(lambda v: isinstance(v, Decimal)).any():
            df[c] = df[c].astype(float)
    return df


# ── 쓰기(INSERT·DELETE) ─────────────────────────────────────────────
def run(sql, params=(), returning=False):
    """INSERT·UPDATE·DELETE 실행. begin(): 성공하면 commit, 에러 나면 rollback
    returning=True → INSERT ... RETURNING 값 반환, 아니면 바뀐 행 수 반환"""
    with engine().begin() as con:
        result = con.exec_driver_sql(sql.replace("?", "%s"), tuple(params))
        out = result.scalar() if returning else result.rowcount
    st.cache_data.clear()                 # 저장해 둔 조회 결과를 비워 → 모든 화면이 바뀐 데이터로 다시 계산
    return out


def tx(steps):
    """여러 SQL을 하나의 트랜잭션으로: steps(ex) 안의 문장이 전부 성공해야 commit, 하나라도 실패하면 전부 취소"""
    with engine().begin() as con:
        ex = lambda sql, params=(): con.exec_driver_sql(sql.replace("?", "%s"), tuple(params))
        out = steps(ex)
    st.cache_data.clear()
    return out


def live(sql, params=()):
    """캐시 없이 지금 DB 상태를 바로 조회 (변경 전후 비교용) → dict 목록"""
    with engine().connect() as con:
        rows = con.exec_driver_sql(sql.replace("?", "%s"), tuple(params)).mappings().all()
    return [dict(r) for r in rows]


DB_ERRORS = {   # PostgreSQL 에러 코드(SQLSTATE) → 화면 안내
    "23505": "중복 등판 · 이 투수는 이 경기에 이미 등판 기록이 있음 (UNIQUE: 선수 시즌 + 경기)",
    "23514": "허용되지 않는 값 · 음수이거나 홈·원정 팀이 같음 (CHECK 제약)",
    "23503": "존재하지 않는 경기·선수를 참조함 (FOREIGN KEY 제약)",
    "23502": "필수 값이 비어 있음 (NOT NULL 제약)",
}


def db_error_text(e):
    orig = getattr(e, "orig", None)
    code = getattr(orig, "sqlstate", None)
    name = getattr(getattr(orig, "diag", None), "constraint_name", None)
    return f"DB가 저장을 거부함: {DB_ERRORS.get(code, str(orig or e))}" + (f" · 제약 이름: {name}" if name else "")


TEAM_CODE = dict(zip(*q("SELECT team_name, team_id FROM TEAM").T.values))   # '한화 이글스' → 'HH'


def role_of(df):
    """보직 표시: 선발로만 / 구원으로만 / 둘 다 등판"""
    return pd.Series(["선발" if s == g else "구원" if s == 0 else "선발+구원"
                      for s, g in zip(df["starts"], df["games"])], index=df.index)


def filter_role(df, role):
    """'선발' = 선발 등판이 1번 이상, '구원' = 구원 등판이 1번 이상 (선발+구원 투수는 양쪽에 모두 포함)"""
    if role == "선발":
        return df[df["starts"] > 0]
    if role == "구원":
        return df[df["starts"] < df["games"]]
    return df


def pitcher_label(r):
    """화면 표시용 이름 (ID 대신 구단·보직·경기 수로 동명이인 구분)"""
    if "#" in r.player_name:                          # 등번호로 구분되는 동명이인
        return f"{r.player_name} · {r.team_name}"
    return f"{r.player_name} · {r.team_name} · {r.role} {int(r.games)}경기"


def search_box(col, label, key, placeholder="선수명 입력"):
    """선수명 입력칸 + 오른쪽 [검색] 버튼. 버튼을 누르거나 Enter를 치면 검색어가 적용됨"""
    with col.form(f"form_{key}", border=False):
        a, b = st.columns([3.4, 1.2], vertical_alignment="bottom")
        term = a.text_input(label, key=key, placeholder=placeholder)
        b.form_submit_button("검색", icon=":material/search:")
    return (term or "").strip()


def search_pitcher(col, key, pool, default_pos, title):
    """이름 검색 → 결과가 여러 명이면 버튼으로 선택. 비워 두면 기본 투수"""
    term = search_box(col, f"{title} 검색", f"q_{key}", "선수명 입력 (예: 류현진)")
    if not term:
        r = pool.iloc[default_pos]
        col.caption(f"기본값: 혹사지수 {default_pos + 1}위 {r['player_name']}")
        return r
    hits = pool[pool["player_name"].str.contains(term, regex=False)].head(12)
    if hits.empty:
        col.warning(f"'{term}' 일치 투수 없음 · 기본 투수 표시")
        return pool.iloc[default_pos]
    if len(hits) == 1:
        return hits.iloc[0]
    pick = col.pills(f"검색 결과 {len(hits)}명", list(range(len(hits))), default=0,
                     format_func=lambda i: pitcher_label(hits.iloc[i]), key=f"p_{key}_{term}")
    return hits.iloc[pick if pick is not None else 0]


def innings(outs):
    return (outs // 3).astype(str) + outs.mod(3).map({0: "", 1: " 1/3", 2: " 2/3"})


# ── 카드 디자인: 직접 그린 투수 일러스트(구단색) + 구단 배지 ─────────────
CARD_CSS = """<style>
[data-testid="stMainBlockContainer"], .block-container{padding-top:2.6rem !important}
header[data-testid="stHeader"]{height:2.5rem;background:transparent}
.kcard{display:flex;gap:18px;align-items:center;background:#fff;border:1px solid #eee;
 border-radius:16px;padding:16px 18px;box-shadow:0 2px 10px rgba(0,0,0,.04);height:100%}
.kcard .ttl{font-size:13px;color:#888;margin-bottom:2px}
.kcard .nm{font-size:24px;font-weight:800;line-height:1.2;color:#222}
.kcard .sub{font-size:13px;color:#666;margin:2px 0 10px}
.kgrid{display:grid;grid-template-columns:repeat(4,auto);gap:4px 18px}
.pcard{background:#fff;border:1px solid #eee;border-radius:16px;overflow:hidden;
 box-shadow:0 2px 10px rgba(0,0,0,.04);height:100%;display:flex;flex-direction:column}
.pcard .band{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 18px;color:#fff}
.pcard .band .ttl2{font-size:12px;opacity:.85;font-weight:700;letter-spacing:.02em}
.pcard .band .nm2{font-size:22px;font-weight:800;line-height:1.2}
.pcard .band .chip{display:inline-flex;align-items:center;gap:4px;background:rgba(255,255,255,.16);
 border-radius:999px;padding:2px 10px;font-size:13px;font-weight:700}
.pcard .band .klvl{color:#333}
.prof{background:#fff;border:1px solid #eee;border-radius:16px;overflow:hidden;
 box-shadow:0 2px 10px rgba(0,0,0,.04);box-sizing:border-box}
.prof .top{height:38px;display:flex;align-items:center;color:#fff;font-size:13px;font-weight:700;
 letter-spacing:.02em}
.prof .row{display:flex;gap:16px;padding:0 18px 14px;align-items:flex-start}
.prof .av{margin-top:10px;flex-shrink:0;background:#fff;border-radius:26px;padding:4px;height:max-content;
 display:flex;align-items:center;justify-content:center}
.prof .info{flex:1;padding-top:14px;min-width:0}
.prof .nm{font-size:27px;font-weight:800;line-height:1.2;color:#222}
.prof .sub{font-size:14px;color:#666;margin:3px 0 12px}
.prof .kgrid{grid-template-columns:repeat(5,minmax(0,1fr));gap:8px 16px}   /* 1줄 부담 · 2줄 성적 */
.prof .kgrid .v{white-space:nowrap}
.cardrow{display:grid;gap:16px;align-items:stretch}
@media (max-width:1250px){.cardrow:not(.keep){grid-template-columns:1fr !important}}
.keep .kgrid{gap:8px 16px;grid-template-columns:repeat(5,max-content)}
.keep .kgrid .k{font-size:12px;white-space:nowrap}.keep .kgrid .v{font-size:17px}
.tight .kgrid{gap:8px 11px}
.seasonprof .sub{line-height:1.7}
.teamrow .prof .nm{font-size:24px}.teamrow .prof .sub{font-size:13px}
.teamrow .kgrid{grid-template-columns:repeat(5,minmax(0,1fr));gap:8px 14px}
.teamrow .kgrid .k{font-size:12px}.teamrow .kgrid .v{font-size:16px;line-height:1.35}.tight .prof .row{gap:12px;padding:0 14px 12px}
.prof .kgrid .k{font-size:13px}.prof .kgrid .v{font-size:19px}
.pcard .body{display:flex;gap:18px;align-items:center;padding:12px 18px;flex:1}
.pcard .kgrid{grid-template-columns:repeat(4,max-content);gap:6px 34px;justify-content:start}
.kgrid .k{font-size:12px;color:#999}.kgrid .v{font-size:16px;font-weight:700;color:#333}
.kbadge{display:inline-flex;align-items:center;justify-content:center;border-radius:50%;
 color:#fff;font-weight:800;flex-shrink:0}
.klvl{display:inline-block;border-radius:10px;padding:1px 8px;font-size:12px;font-weight:700}
</style>"""


def pitcher_svg(color, size=104, number="", jersey="color", tired=False):
    """원본 일러스트: 얼굴 없는 기본 프로필형 투수 (모자·유니폼만 구단색, 로고 없음)
    tired=True → 혹사지수 1위용 지친 얼굴 (TIRED_STYLE: 처진 눈+다크서클 / 눈물)"""
    TEAR = ('<g stroke="#5a3a2a" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" fill="none">'
            '<polyline points="50.5,59.3 54.8,61.8 50.5,64.3"/><polyline points="69.5,59.3 65.2,61.8 69.5,64.3"/>'
            '<path d="M57.4 69.6 Q60 68 62.6 69.6"/></g>'                                          # 살짝 처진 입
            '<path d="M52.6 64.6 Q51.3 67 52.6 68 Q53.9 67 52.6 64.6 Z" fill="#a8dcff" stroke="#5aa9e6" stroke-width=".5"/>'
            '<path d="M67.4 64.6 Q66.1 67 67.4 68 Q68.7 67 67.4 64.6 Z" fill="#a8dcff" stroke="#5aa9e6" stroke-width=".5"/>'
            '<ellipse cx="48.6" cy="66.6" rx="2.6" ry="1.4" fill="#ff9a9a" opacity=".35"/>'
            '<ellipse cx="71.4" cy="66.6" rx="2.6" ry="1.4" fill="#ff9a9a" opacity=".35"/>')
    DARK = ('<path d="M49.4 63.6 Q52.5 70 55.6 63.6 Q52.5 66 49.4 63.6 Z '
            'M64.4 63.6 Q67.5 70 70.6 63.6 Q67.5 66 64.4 63.6 Z" fill="#6b5f9e" opacity=".62"/>'   # 축 처진 다크서클
            '<path d="M55 60.6 Q52.6 60.9 50.2 62.8 M65 60.6 Q67.4 60.9 69.8 62.8" stroke="#3a2a20" '
            'stroke-width="1.7" stroke-linecap="round" fill="none"/>'                               # 9시 20분 처진 눈
            '<path d="M57.4 69.6 H62.6" stroke="#5a3a2a" stroke-width="1.4" '
            'stroke-linecap="round" fill="none"/>')                                                 # 일자 입
    face = {"tear": TEAR, "dark": DARK}.get(TIRED_STYLE, TEAR) if tired else ""
    cid = "p" + color[1:] + jersey[0]
    skin, skin_d, ear = "#f3c6a1", "#e3a985", "#ebb791"
    body = color if jersey == "color" else "#ffffff"
    pipe = "#ffffff" if jersey == "color" else color
    shade = "#000" if jersey == "color" else color
    svg = f'''<svg viewBox="0 0 120 120" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg">
<defs><clipPath id="{cid}"><rect x="0" y="0" width="120" height="120" rx="22"/></clipPath></defs>
<rect x="0" y="0" width="120" height="120" rx="22" fill="#f2f3f6"/>
<g clip-path="url(#{cid})">
<path d="M14 124 Q16 99 38 92 L49 87.5 L71 87.5 L82 92 Q104 99 106 124 Z" fill="{body}"/>
<path d="M14 124 Q16 99 38 92 L49 87.5 L71 87.5 L82 92 Q104 99 106 124 Z" fill="none" stroke="#000" stroke-opacity=".08" stroke-width="1"/>
<path d="M49 88 Q39 97 30 124 M71 88 Q81 97 90 124" fill="none" stroke="{pipe}" stroke-width="1.6" stroke-opacity=".9"/>
<path d="M51 74 L69 74 L69 88 Q60 95 51 88 Z" fill="{skin_d}"/>
<path d="M48.5 87 Q60 103 71.5 87" fill="{shade}" fill-opacity=".14"/>
<path d="M48.5 87 Q60 103 71.5 87" fill="none" stroke="{pipe}" stroke-width="3" stroke-linecap="round"/>
<path d="M60 101 L60 124" stroke="{shade}" stroke-opacity=".15" stroke-width="1.2"/>
<circle cx="63" cy="107" r="1.4" fill="{pipe}" opacity=".9"/><circle cx="63" cy="116" r="1.4" fill="{pipe}" opacity=".9"/>
</g>
<g transform="translate(60 60) scale(1.16) translate(-60 -60)">
<ellipse cx="45" cy="58" rx="3.6" ry="5.6" fill="{ear}"/>
<ellipse cx="75" cy="58" rx="3.6" ry="5.6" fill="{ear}"/>
<ellipse cx="60" cy="56" rx="15.5" ry="18.5" fill="{skin}"/>
<path d="M46 50 Q60 55 74 50 L74 55 Q60 60 46 55 Z" fill="#000" opacity=".07"/>
<path d="M44 50 Q43 29.5 60 28.5 Q77 29.5 76 50 Z" fill="{color}"/>
<path d="M44 50 Q43 29.5 60 28.5 Q68 29 72.5 33 Q60 31.5 52.5 37 Q47 42 47.5 50 Z" fill="#fff" opacity=".16"/>
<path d="M60 29 L60 49" stroke="#000" stroke-opacity=".12" stroke-width="1"/>
<circle cx="60" cy="29" r="1.9" fill="{color}"/>
<path d="M42.5 49 Q60 45 77.5 49 Q76.5 56 60 57 Q43.5 56 42.5 49 Z" fill="{color}"/>
<path d="M42.5 49 Q60 45 77.5 49 Q76.5 56 60 57 Q43.5 56 42.5 49 Z" fill="#000" opacity=".18"/>
{face}
</g>
</svg>'''
    return " ".join(line.strip() for line in svg.splitlines())


TIRED_STYLE = "dark"   # 혹사지수 1위 얼굴: "dark"(처진 눈+다크서클) / "tear"(눈물)
LOGO_DIR = Path(__file__).parent / "logos"   # 로고 파일: logos/HH.png 처럼 구단 코드로 저장
LOGO_MIME = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".webp": "image/webp"}


def logo_uri(team_name):
    """logos 폴더에서 그 구단의 로고를 찾아 data URI로 (없으면 None).
    같은 구단 파일이 여러 개면 가장 최근에 저장한 파일을 쓰고, 파일이 바뀌면 자동으로 다시 읽음"""
    code = TEAM_CODE.get(team_name)
    if not code or not LOGO_DIR.exists():
        return None
    files = [p for p in LOGO_DIR.iterdir()
             if p.stem.upper() == code and p.suffix.lower() in LOGO_MIME]
    if not files:
        return None
    p = max(files, key=lambda f: f.stat().st_mtime)
    return _read_logo(str(p), p.stat().st_mtime)


@st.cache_data
def _read_logo(path, mtime):   # mtime이 바뀌면(파일을 다시 저장하면) 새로 읽음
    p = Path(path)
    return f"data:{LOGO_MIME[p.suffix.lower()]};base64,{base64.b64encode(p.read_bytes()).decode()}"


def small_logo(team_name, size=18):
    uri = logo_uri(team_name)
    return (f'<img src="{uri}" style="width:{size}px;height:{size}px;object-fit:contain;'
            f'vertical-align:-4px;margin-right:4px">') if uri else ""


def team_badge(team_name, size=64):
    uri = logo_uri(team_name)
    if uri:   # 로고 파일이 있으면 로고, 없으면 구단색 배지
        return (f'<img src="{uri}" style="width:{size}px;height:{size}px;object-fit:contain;'
                f'flex-shrink:0">')
    color = TEAM_COLOR.get(team_name, "#888")
    short = TEAM_SHORT.get(team_name, team_name)
    fs = int(size * (0.34 if len(short) <= 2 else 0.27))
    return (f'<span class="kbadge" style="width:{size}px;height:{size}px;background:{color};'
            f'font-size:{fs}px">{short}</span>')


def stat_grid(items):
    return ('<div class="kgrid">' + "".join(
        f'<div><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v in items) + "</div>")


def level_pill(level_icon):
    return (f'<span class="klvl" style="background:{LEVEL_BG.get(level_icon, "#eee")}">'
            f'{level_icon}</span>')


def profile_card(color, title, avatar_html, name_html, sub_html, body_html, av_w=104):
    """팀 색 상단 띠 + 띠에 걸친 아바타 + 오른쪽에 이름·소속 → 아래 기록 (프로필형 카드)"""
    return (f'<div class="prof"><div class="top" style="background:{color};padding-left:18px">'
            f'{title}</div><div class="row"><div class="av">{avatar_html}</div>'
            f'<div class="info"><div class="nm">{name_html}</div>'
            + (f'<div class="sub">{sub_html}</div>' if sub_html else '<div style="height:8px"></div>')
            + f'{body_html}</div></div></div>')


def band_card(color, title, name, chips, body):
    """팀 색 띠(제목·이름·칩) + 본문으로 된 카드"""
    chip_html = "".join(f'<span class="chip">{c}</span>' for c in chips)
    return (f'<div class="pcard"><div class="band" style="background:{color}">'
            f'<span class="ttl2">{title}</span><span class="nm2">{name}</span>{chip_html}</div>'
            f'<div class="body">{body}</div></div>')


def pitcher_card(r, title="", number="", tired=None, accent=False, avatar=104):
    color = TEAM_COLOR.get(r["team_name"], "#888")
    era = "—" if pd.isna(r["era_official"]) else f"{r['era_official']:.2f}"
    lv = LEVEL_FG.get(r["level"], "#333")
    opp = "—" if pd.isna(r["opp_avg"]) else f"{r['opp_avg']:.3f}".lstrip("0")
    def n(c):
        v = r.get(c)
        return "—" if v is None or pd.isna(v) else f"{int(v)}"
    # 1줄 = 부담, 2줄 = 성적
    items = [("혹사지수", f'<span style="color:{lv}">{int(r["season_workload"]):,}</span>'),
             ("평균 가중치", f"×{r['avg_weight']:.2f}"),
             ("2연투/3연투+", f"{int(r['back_to_back'])} / {int(r['three_plus'])}"),
             ("등판", f"{int(r['games'])}경기"), ("투구 수", f"{int(r['pitches']):,}"),
             ("ERA", era), ("승 – 패", f"{n('w_off')}승 {n('l_off')}패"),
             ("홀드", n("h_off")), ("세이브", n("s_off")), ("이닝", r["innings_text"])]
    if tired is None:                                    # 따로 지정 안 하면: 리그 혹사지수 1위면 >< 얼굴
        tired = int(r["season_workload"]) >= MAX_W
    # 프로필형: 팀 색 띠에 아바타가 걸치고, 오른쪽에 이름·소속, 그 아래 기록
    sub = (f'{small_logo(r["team_name"])}<b style="color:{color}">{r["team_name"]}</b> · {r["role"]} · '
           f'{level_pill(r["level"])}')
    return profile_card(color, title, pitcher_svg(color, size=avatar, number=number, tired=tired),
                        r["player_name"], sub, stat_grid(items), av_w=avatar)


def html(target, markup):
    target.markdown(markup, unsafe_allow_html=True)


# ── 공통 데이터 ──────────────────────────────────────────────────────
html(st, CARD_CSS)
seasons = q("SELECT season_id FROM SEASON ORDER BY season_id DESC")["season_id"].tolist()
MENU = [":material/groups: 구단별 투수 현황", ":material/local_fire_department: 투수 혹사지수",
        ":material/timeline: 시즌별 성적 비교", ":material/bar_chart: 팀별 혹사지수 비교",
        ":material/compare_arrows: 두 투수 비교", ":material/edit_note: 데이터 관리"]

# ① 최상단: 연도 콤보박스 (+ 혹사지수 설명 버튼)
h_season, h_help, _ = st.columns([1.3, 1.3, 6.4], vertical_alignment="bottom")   # 시즌 옆에 설명 버튼
season = h_season.selectbox("시즌", seasons, key="season")
with h_help.popover("혹사지수란?"):
    st.markdown(
        "**등판별 혹사지수**  \n= 투구 수 × 최근 7일(당일 포함) 등판일수  \n"
        "· 선발 등판은 가중치 1  \n· 더블헤더는 하루로 계산  \n\n"
        "**예시** (매일 20구씩 3연투)  \n1일째 20 → 2일째 40 → 3일째 60점  \n"
        "하루 휴식 후에도 최근 7일 내 등판은 계속 누적  \n\n"
        "**평균 가중치** = 혹사지수 ÷ 투구 수  \n"
        "연투로 몰아 던진 정도 (×1.0 = 연투 없음)  \n\n"
        "**경기당 불펜 혹사지수** = 팀 불펜 혹사지수 ÷ 경기 수  \n\n"
        "**단계**: 시즌 내 상·중·하위 ⅓  \n"
        "※ '높음'은 부상 위험이나 의학적 혹사를 뜻하지 않음")

# ② 이름 + 제목
html(st, '<div style="margin:6px 0 12px">'
         '<div style="font-size:15px;font-weight:800;letter-spacing:.18em;color:#d62828">'
         'PITCH LOAD <span style="letter-spacing:.05em">· 피치로드</span></div>'
         f'<div style="font-size:34px;font-weight:800;line-height:1.3;color:#1f2430;margin-top:2px">'
         f'{season} KBO 투수 등판 부담 추적</div>'
         '<div style="width:64px;height:5px;border-radius:3px;background:#d62828;margin-top:8px"></div>'
         '</div>')

# ③ 기능 메뉴
menu = st.segmented_control("기능", MENU, default=MENU[0], key="menu",
                            label_visibility="collapsed") or MENU[0]
st.write("")

summary = q("SELECT * FROM V_WORKLOAD_LEVEL WHERE season_id = ?", (season,))
_off_cols = q("""SELECT column_name AS name FROM information_schema.columns
                 WHERE table_name = 'season_stats_official'""")["name"].tolist()
_game_cols = q("""SELECT column_name AS name FROM information_schema.columns
                  WHERE table_name = 'game'""")["name"].tolist()
if "back_number" not in summary or "wins_official" not in _off_cols or "home_score" not in _game_cols:   # 스키마가 예전 버전이면 안내하고 멈춤
    st.error("DB 서버에 최신 스키마가 없음 · schema_pg.sql로 테이블·뷰 생성 후 새로고침")
    st.stop()
summary["player_name"] = [n if pd.isna(b) else f"{n} #{b}"              # 동명이인 등번호 표시
                          for n, b in zip(summary["player_name"], summary["back_number"])]
summary["role"] = role_of(summary)
summary["level"] = summary["workload_level"].map(LEVEL_ICON)
summary["avg_weight"] = (summary["season_workload"] / summary["pitches"]).round(2)
summary["avg_pitches"] = (summary["pitches"] / summary["games"]).round(2)   # 등판당 투구 수 (소수 둘째 자리)
_whs = q("""SELECT ps.player_id, SUM(o.wins_official) AS w_off, SUM(o.losses_official) AS l_off,
                   SUM(o.holds_official) AS h_off,
                   SUM(o.saves_official) AS s_off
            FROM SEASON_STATS_OFFICIAL o JOIN PLAYER_SEASON ps USING (player_season_id)
            WHERE ps.season_id = ? GROUP BY ps.player_id""", (season,))
summary = summary.merge(_whs, on="player_id", how="left")
# 비율 지표 (투구 데이터): 이닝당 출루 · 9이닝당 삼진 · 9이닝당 볼넷·사구
_rate = q("""SELECT player_season_id,
                    ROUND((SUM(hits_allowed) + SUM(walks_hbp)) * 3.0 / NULLIF(SUM(outs_recorded), 0), 2) AS onbase_ip,
                    ROUND(SUM(strikeouts) * 27.0 / NULLIF(SUM(outs_recorded), 0), 2) AS k9,
                    ROUND(SUM(walks_hbp) * 27.0 / NULLIF(SUM(outs_recorded), 0), 2) AS bb9
             FROM V_APPEARANCE_WORKLOAD WHERE season_id = ? GROUP BY player_season_id""", (season,))
summary = summary.merge(_rate, on="player_season_id", how="left")
MAX_W = int(summary["season_workload"].max()) if len(summary) else 1

team_df = q("SELECT * FROM V_TEAM_SEASON_SUMMARY WHERE season_id = ?", (season,))
bullpen = q("""SELECT team_id,
                      SUM(CASE WHEN appearance_type = '구원' THEN workload_index END) AS bullpen_workload,
                      SUM(CASE WHEN appearance_type = '구원' THEN pitch_count END) AS bullpen_pitches
               FROM V_APPEARANCE_WORKLOAD WHERE season_id = ? GROUP BY team_id""", (season,))
team_df = team_df.merge(bullpen, on="team_id").sort_values("bullpen_workload", ascending=False)
# 정규시즌 순위·승무패 (경기 최종 점수로 계산한 V_TEAM_STANDINGS)
standings = q("""SELECT team_id, final_rank, wins, draws, losses, win_pct, rank_note
                 FROM V_TEAM_STANDINGS WHERE season_id = ?""", (season,))
team_df = team_df.merge(standings, on="team_id", how="left")
team_df["games_played"] = q("""SELECT team_id, COUNT(*) AS g FROM (
        SELECT home_team_id AS team_id FROM GAME WHERE season_id = ?
        UNION ALL SELECT away_team_id FROM GAME WHERE season_id = ?) x GROUP BY team_id""",
    (season, season)).set_index("team_id")["g"].reindex(team_df["team_id"]).values
team_df["bp_per_game"] = (team_df["bullpen_workload"] / team_df["games_played"]).round(0)   # 경기당 (양)
team_df["bp_weight"] = (team_df["bullpen_workload"] / team_df["bullpen_pitches"]).round(2)  # 평균 가중치 (연투 강도)


# 구단 목록 순서: 가나다순 (영문 구단명이 먼저 · 시즌과 관계없이 항상 같은 순서)
TEAM_ORDER = sorted(TEAM_COLOR)


def record_text(t, short=False):
    """정규시즌 순위 + 승무패 표기"""
    if pd.isna(t["final_rank"]):
        return "—"
    wdl = (f"{int(t['wins'])}-{int(t['draws'])}-{int(t['losses'])}" if short
           else f"{int(t['wins'])}승 {int(t['draws'])}무 {int(t['losses'])}패")
    return f"정규 {int(t['final_rank'])}위 · {wdl}"


SUMMARY_COLS = {
    "player_name": "투수", "team_name": "구단", "role": "보직", "games": "경기",
    "starts": "선발", "innings_text": "이닝", "pitches": "투구 수", "avg_pitches": "등판당 투구",
    "back_to_back": "2연투", "three_plus": "3연투+", "season_workload": "혹사지수",
    "avg_weight": "평균 가중치", "level": "단계",
    # ↑ 부담 지표 / ↓ 성적 지표
    "era_official": "ERA", "w_off": "승", "l_off": "패", "h_off": "홀드", "s_off": "세이브",
    "opp_avg": "피안타율", "onbase_ip": "이닝당 출루", "k9": "9이닝당 삼진", "bb9": "9이닝당 볼넷·사구",
}
try:   # 칸 정렬 옵션(alignment)이 있는 Streamlit 버전인지 확인
    ALIGN_OK = "alignment" in inspect.signature(st.column_config.Column).parameters
except (TypeError, ValueError):
    ALIGN_OK = False

COL_CFG = {
    "혹사지수": st.column_config.Column(
        "혹사지수", width="medium", **({"alignment": "left"} if ALIGN_OK else {}),
        help="투구 수 × 최근 7일 등판일수 (선발=1)의 시즌 합계 · 막대·숫자 색 = 단계"),
    "투구 수": st.column_config.NumberColumn("투구 수", format="localized"),
    "평균 가중치": st.column_config.NumberColumn("평균 가중치", format="×%.2f",
                                            help="혹사지수 ÷ 투구 수"),
    "피안타율": st.column_config.NumberColumn("피안타율", format="%.3f"),
    "ERA": st.column_config.NumberColumn("ERA", format="%.2f", help="평균자책점 · KBO 기록실 기준"),
    "등판당 투구": st.column_config.NumberColumn("등판당 투구", format="%.2f", help="투구 수 ÷ 등판 수"),
    **{c: st.column_config.NumberColumn(c, format="%d", help="KBO 기록실 시즌 기록")
       for c in ["승", "패", "홀드", "세이브"]},
    "이닝당 출루": st.column_config.NumberColumn(
        "이닝당 출루", format="%.2f", help="(피안타 + 볼넷 + 사구) ÷ 이닝 · WHIP과 비슷하지만 사구 포함"),
    "9이닝당 삼진": st.column_config.NumberColumn("9이닝당 삼진", format="%.2f"),
    "9이닝당 볼넷·사구": st.column_config.NumberColumn(
        "9이닝당 볼넷·사구", format="%.2f", help="데이터에서 볼넷과 몸에 맞는 공이 합쳐져 있음"),
    "단계": st.column_config.Column("단계", help="시즌 혹사지수 상·중·하위 ⅓ · 오름차순 정렬 시 낮음부터 (같은 단계는 혹사지수 낮은 순)"),
}


def workload_bar(v, width=10, top=None):
    """혹사지수를 글자 막대로: 최댓값(기본: 선택한 시즌 1위) 대비 길이 (1/8칸 단위)"""
    top = top or MAX_W
    eighths = round(v / top * width * 8) if top else 0
    full, part = divmod(max(eighths, 1), 8)
    return "█" * full + ("▏▎▍▌▋▊▉"[part - 1] if part else "") + f"  {int(v):,}"


LEVEL_ORDER = {"🟢 낮음": 1, "🟡 보통": 2, "🔴 높음": 3}
LEVEL_OF = {v: k for k, v in LEVEL_ORDER.items()}
LEVEL_KEY = 10_000_000   # 단계 정렬값 = 단계 순서 × 1천만 + 혹사지수


def table_height(key, n_rows):
    """표 길이 선택 (10줄 / 20줄 / 전체). 10줄 이하인 표는 선택 없이 전부 보여 줌"""
    if n_rows <= 10:
        return {"height": n_rows * 35 + 40}
    try:                                   # 오른쪽 끝에 붙이기 (Streamlit 1.48+)
        c = st.container(horizontal=True, horizontal_alignment="right")
    except TypeError:                      # 예전 버전: 좁은 오른쪽 칸
        _, c = st.columns([8, 2])
    opt = c.segmented_control("표 길이", ["10줄", "20줄", "전체"], default="10줄", key=f"h_{key}",
                              label_visibility="collapsed") or "10줄"
    rows = {"10줄": 10, "20줄": 20}.get(opt, n_rows)
    return {"height": min(rows, n_rows) * 35 + 40}


def show_table(df, cols, extra=None, key="tbl", note=None):
    if df.empty:                           # 검색·필터 결과가 없으면 빈 표 대신 안내 (빈 표 서식 계산 시 에러 방지)
        st.info("조건에 맞는 투수 없음 · 선수명이나 필터 변경 필요")
        return
    out = df[cols].rename(columns=SUMMARY_COLS)
    labels = out["단계"].copy() if "단계" in out else None
    if labels is not None and "혹사지수" in out:
        # 단계 칸의 실제 값은 숫자(단계 순서 + 혹사지수)로 두고 화면에는 단계 이름만 표시
        # → 단계 열 오름차순 정렬 시 낮음→보통→높음, 같은 단계 안에서는 혹사지수 낮은 순
        out["단계"] = labels.map(LEVEL_ORDER) * LEVEL_KEY + out["혹사지수"].astype(int)
    if labels is not None and "혹사지수" in out and not ALIGN_OK:
        # 정렬 옵션이 없는 버전: 막대를 글자로 바꿔 왼쪽 정렬 (혹사지수 열 클릭 정렬은 글자 기준)
        out["혹사지수"] = out["혹사지수"].map(workload_bar)
    styled = out.style
    if labels is not None:
        lab = lambda i: labels.loc[i]
        styled = styled.apply(lambda col: [f"background-color: {LEVEL_BG.get(lab(i), '')}"
                                           for i in col.index], subset=["단계"])
        if "혹사지수" in out:
            styled = styled.format(lambda v: LEVEL_OF.get(int(v) // LEVEL_KEY, ""), subset=["단계"])
    if "구단" in out:
        styled = styled.map(lambda v: f"color: {TEAM_COLOR.get(v, '')}; font-weight: 600",
                            subset=["구단"])
    if labels is not None and "혹사지수" in out:
        # 혹사지수 칸: 막대 + 숫자, 색은 단계와 같게
        if ALIGN_OK:
            styled = styled.format(workload_bar, subset=["혹사지수"])
        styled = styled.apply(
            lambda col: [f"color: {LEVEL_FG.get(labels.loc[i], '')}; "
                         f"background-color: {LEVEL_BG.get(labels.loc[i], '')}; font-weight: 700"
                         for i in col.index], subset=["혹사지수"])
    h = table_height(key, len(out))          # 표 길이 버튼 → 안내 문구 → 표 순서
    if note:
        st.caption(note)
    st.dataframe(styled, column_config=COL_CFG | (extra or {}), hide_index=True, width="stretch", **h)


# ── 시즌 요약판 ──────────────────────────────────────────────────────


# ── ① 구단별 투수 현황 ───────────────────────────────────────────────
def page_team():
    teams = pd.DataFrame({"team_name": TEAM_ORDER})   # 가나다순
    c1, c2, c3 = st.columns([2, 2, 3])
    team = c1.selectbox("구단", teams["team_name"], key="team")
    role = c2.radio("보직", ["전체", "선발", "구원"], horizontal=True, key="role1",
                    help="선발: 선발 등판 1번 이상 · 구원: 구원 등판 1번 이상 (선발 = 그 경기 팀의 첫 번째 투수)")
    name = search_box(c3, "선수명 검색", "name1", "선수명 입력 (예: 류현진)")
    df = filter_role(summary[summary["team_name"] == team], role)
    if name:
        df = df[df["player_name"].str.contains(name, regex=False)]
    df = df.sort_values("season_workload", ascending=False)
    t_color = TEAM_COLOR.get(team, "#888")
    team_all = summary[summary["team_name"] == team]
    if team_all.empty or team not in set(team_df["team_name"]):
        st.info(f"{season} 시즌 {team} 등판 기록 없음")
        return
    top_t = team_all.sort_values("season_workload", ascending=False).iloc[0]   # 구단 내 혹사지수 1위
    # 팀 성적: 순위·승무패는 경기 결과(V_TEAM_STANDINGS), ERA·홀드·세이브는 기록실 투수 기록 합계
    rec = q("""SELECT SUM(o.saves_official) AS sv, SUM(o.holds_official) AS hld,
                      SUM(o.earned_runs_official) AS er, SUM(o.outs_official) AS outs
               FROM SEASON_STATS_OFFICIAL o JOIN PLAYER_SEASON ps USING (player_season_id)
               JOIN TEAM t USING (team_id)
               WHERE ps.season_id = ? AND t.team_name = ?""", (season, team)).iloc[0]
    st_row = team_df[team_df["team_name"] == team].iloc[0]
    team_era = "—" if not rec["outs"] else f"{rec['er'] * 27 / rec['outs']:.2f}"
    rank_txt = "—" if pd.isna(st_row["final_rank"]) else f"{int(st_row['final_rank'])}위"
    # 순위·승무패는 이름 아래 한 줄로 → 두 카드의 기록 줄(제목/값) 높이가 똑같이 맞음
    bp_row = team_df[team_df["team_name"] == team].iloc[0]
    grid = stat_grid([("팀 ERA", team_era), ("홀드", f"{int(rec['hld'] or 0)}"),
                      ("세이브", f"{int(rec['sv'] or 0)}"),
                      ("2연투", f"{int(team_all['back_to_back'].sum())}회"),
                      ("등판 투수", f"{len(team_all)}명"),
                      ("경기당 불펜", f"{int(bp_row['bp_per_game']):,}")])
    rec_line = (f'<b style="color:#333">정규시즌 {rank_txt}</b> · '
                f"{int(st_row['wins'])}승 {int(st_row['draws'])}무 {int(st_row['losses'])}패")
    left = profile_card(t_color, f"{season} 시즌 팀 투수 성적", team_badge(team, 64),
                        f'<span style="color:{t_color}">{team}</span>', rec_line,
                        grid.replace('class="kgrid"', 'class="kgrid" style="grid-template-columns:repeat(3,minmax(0,1fr))"'),
                        av_w=64)
    # 두 카드를 한 줄(grid)에 넣어 높이를 똑같이 맞춤 · 구단 1위도 >< 얼굴
    html(st, f'<div class="cardrow keep teamrow" style="grid-template-columns:1fr 1.5fr">'
             f'{left}{pitcher_card(top_t, f"{team} 혹사지수 1위", tired=True)}</div>')
    st.write("")
    show_table(df, list(SUMMARY_COLS), key="team",
               note="순위·승무패는 경기 최종 점수로 계산 · 팀 ERA·홀드·세이브는 KBO 기록실 투수 개인 기록 합계 "
                    "(시즌 중 이적 투수는 시즌 전체 기록이 마지막 소속 구단에 합산)")

# ── ② 투수 혹사지수 ──────────────────────────────────────────────────
def page_workload():
    # 리그 혹사지수 1위 · 불펜 부담 1위 팀 카드 (이 메뉴에서만 표시)
    top = summary.sort_values("season_workload", ascending=False).iloc[0]
    top_team = team_df.iloc[0]
    # 불펜 부담 팀 카드 (띠 없는 기본 카드: 1위 팀 + 2~4위 팀 칸, 칸마다 그 팀 색)
    first = (f'<div style="display:flex;gap:16px;align-items:center">{team_badge(top_team["team_name"], 72)}<div>'
             f'<div class="ttl">불펜 부담 1위 팀 · 구원 등판 기준</div><div class="nm">{top_team["team_name"]}</div>'
             f'<div class="sub" style="margin:2px 0 6px"><b>{record_text(top_team)}</b></div>' + stat_grid([
                 ("경기당 불펜 혹사지수", f"{int(top_team['bp_per_game']):,}"),
                 ("평균 가중치", f"×{top_team['bp_weight']:.2f}"),
                 ("2연투", f"{int(top_team['back_to_back'])}회")]).replace(
                 "repeat(4,auto)", "repeat(3,max-content)").replace('class="kgrid"',
                 'class="kgrid" style="gap:4px 28px"') + '</div></div>')
    rows = "".join(                                                   # 2~4위 팀: 작은 칸을 가로로
        f'<div style="background:#f7f8fa;border-radius:10px;padding:8px 12px;'
        f'border-top:3px solid {TEAM_COLOR.get(t["team_name"], "#888")}">'
        f'<div style="font-size:11px;color:#999;font-weight:700">불펜 부담 {i}위</div>'
        f'<div style="font-size:13px;font-weight:800;white-space:nowrap;'
        f'color:{TEAM_COLOR.get(t["team_name"], "#555")}">{small_logo(t["team_name"], 16)}'
        f'{TEAM_SHORT.get(t["team_name"], t["team_name"])}</div>'
        f'<div style="font-size:13px;font-weight:700;color:#333">경기당 {int(t["bp_per_game"]):,} '
        f'<span style="color:#999;font-weight:600">· ×{t["bp_weight"]:.2f}</span></div>'
        f'<div style="font-size:11px;color:#777;margin-top:2px;white-space:nowrap">{record_text(t, short=True)}</div></div>'
        for i, (_, t) in enumerate(team_df.iloc[1:4].iterrows(), start=2))
    rows = f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px">{rows}</div>'
    right = (f'<div class="kcard" style="flex-direction:column;align-items:stretch;justify-content:center;'
             f'gap:12px;height:auto">{first}{rows}</div>')
    # 두 카드를 한 줄(grid)에 넣어 높이를 똑같이 맞춤
    html(st, f'<div class="cardrow keep" style="grid-template-columns:1.45fr 1fr">'
             f'{pitcher_card(top, f"{season} 혹사지수 1위", number="1", avatar=96)}{right}</div>')
    st.write("")
    st.subheader("혹사지수 순위")
    c1, c2, c3, c4 = st.columns([2, 2.6, 1.8, 2.2])
    role2 = c1.radio("보직", ["전체", "선발", "구원"], horizontal=True, key="role2")
    lvl2 = c2.radio("단계", ["전체", "높음", "보통", "낮음"], horizontal=True, key="lvl2")
    order2 = c3.radio("정렬", ["높은 순", "낮은 순"], horizontal=True, key="order2")
    rank = filter_role(summary, role2).sort_values("season_workload", ascending=False).copy()
    rank["순위"] = range(1, len(rank) + 1)          # 순위는 정렬·단계와 관계없이 '높은 순' 기준
    if lvl2 != "전체":
        rank = rank[rank["workload_level"] == lvl2]
    n_max = max(len(rank), 1)
    top_n = c4.slider("표시 인원", 1, n_max, min(20, n_max), key=f"topn_{role2}_{lvl2}") \
        if n_max > 1 else 1
    rank = rank.sort_values("season_workload", ascending=(order2 == "낮은 순")).head(top_n)
    st.caption(f"조건에 맞는 투수 {n_max if len(rank) else 0}명 중 {len(rank)}명 표시 · "
               "순위는 그 보직 안에서 혹사지수 높은 순")
    SUMMARY_COLS["순위"] = "순위"
    show_table(rank, ["순위"] + [c for c in SUMMARY_COLS if c != "순위"], key="rank")

    st.divider()
    st.subheader("투수별 등판 일지")
    opts = summary.sort_values("season_workload", ascending=False)   # 혹사지수 순 (순위 계산용 전체 목록)
    # 검색 박스 → 구단 선택 → 투수 선택 (시즌별 성적 비교와 같은 방식)
    term = search_box(st, "선수 검색", "q_log", "선수명 입력 (예: 류현진)")
    f1, f2 = st.columns([1, 2])
    team2 = f1.selectbox("구단", ["전체 구단"] + TEAM_ORDER, key="team_log")
    cand = opts
    if term:
        cand = cand[cand["player_name"].str.contains(term, regex=False)]
    if team2 != "전체 구단":
        cand = cand[cand["team_name"] == team2]
    if cand.empty:
        st.warning("조건에 맞는 투수 없음 · 검색어나 구단 변경 필요")
        return
    pick = f2.selectbox(f"투수 ({len(cand)}명 · 혹사지수 높은 순)", range(len(cand)),
                        key=f"pick2_{term}_{team2}",
                        format_func=lambda i: pitcher_label(cand.iloc[i]))
    row = cand.iloc[pick]
    log = q("""SELECT game_date AS 등판일, appearance_type AS 구분, pitch_count AS 투구수,
                      outs_recorded, rest_days AS 휴식일, consecutive_days AS 연속등판,
                      days_last7 AS 최근7일등판, workload_weight AS 가중치,
                      workload_index AS 혹사지수, hits_allowed AS 피안타, runs_allowed AS 실점
               FROM V_APPEARANCE_WORKLOAD
               WHERE player_season_id = ? ORDER BY game_date, appearance_id""",
            (int(row["player_season_id"]),))
    log["이닝"] = innings(log["outs_recorded"])
    rank_no = int(opts["season_workload"].rank(ascending=False, method="min")[row.name])
    html(st, pitcher_card(row, f"{season} 시즌 · 혹사지수 {rank_no}위", number=str(rank_no)))

    cdf = (log.groupby("등판일", as_index=False)
              .agg(투구수=("투구수", "sum"), 가중치=("가중치", "max"), 혹사지수=("혹사지수", "sum")))
    cdf["등판일"] = pd.to_datetime(cdf["등판일"])
    show(st, alt.Chart(cdf).mark_bar(size=7, cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        x=ax_x("등판일:T", axis={"format": "%-m월", "tickCount": "month"}),
        y=ax_y("혹사지수:Q", "등판별 혹사지수"),
        color=alt.Color("가중치:O", title="최근 7일 등판일수",
                        scale=alt.Scale(domain=list(range(1, 8)), range=WEIGHT_COLORS),
                        legend=alt.Legend(orient="top", direction="horizontal")),
        tooltip=[alt.Tooltip("등판일:T", title="등판일", format="%Y-%m-%d"),
                 alt.Tooltip("투구수:Q", title="투구 수"),
                 alt.Tooltip("가중치:O", title="최근 7일 등판"),
                 alt.Tooltip("혹사지수:Q", title="혹사지수")]), height=300)
    st.caption("막대 색이 진할수록 최근 7일 내 등판이 잦은 상태에서 던진 경기")
    st.dataframe(log[["등판일", "구분", "투구수", "이닝", "휴식일", "연속등판", "최근7일등판",
                      "가중치", "혹사지수", "피안타", "실점"]],
                 hide_index=True, width="stretch", **table_height("log", len(log)))

# ── ③ 시즌별 성적 비교 ───────────────────────────────────────────────
def page_season():
    st.subheader("투수 시즌별 부담과 성적 변화")
    allp = q("""SELECT p.player_id, p.player_name,
                       STRING_AGG(DISTINCT t.team_name, ',') AS team_name,
                       MIN(ps.season_id) AS first_s, MAX(ps.season_id) AS last_s,
                       (SELECT ps2.back_number FROM PLAYER_SEASON ps2
                        WHERE ps2.player_id = p.player_id AND ps2.back_number IS NOT NULL
                        ORDER BY ps2.season_id DESC LIMIT 1) AS bn,
                       COUNT(DISTINCT ps.season_id) AS n_seasons
                FROM PLAYER p JOIN PLAYER_SEASON ps USING (player_id)
                JOIN TEAM t USING (team_id)
                GROUP BY p.player_id ORDER BY p.player_name""")   # 한 시즌만 뛴 투수도 포함
    # 소속 구단 흐름은 '처음 등판한 날짜' 순서로 (위 STRING_AGG는 이름순)
    first_day = q("""SELECT player_id, t.team_name, MIN(game_date) AS d
                     FROM V_APPEARANCE_WORKLOAD JOIN TEAM t USING (team_id)
                     GROUP BY player_id, t.team_name""")
    flow = (first_day.sort_values("d").groupby("player_id")["team_name"]
            .agg(lambda x: ",".join(x)))
    allp["team_name"] = allp["player_id"].map(flow).fillna(allp["team_name"])
    # 검색 박스 → 구단 선택 → 선수 선택 (검색어·구단으로 목록을 좁힘)
    term = search_box(st, "선수 검색", "q_season", "선수명 입력 (예: 류현진)")
    f1, f2 = st.columns([1, 2])
    team_opts = ["전체 구단"] + TEAM_ORDER
    team3 = f1.selectbox("구단", team_opts, key="team3",
                         help="그 구단에서 뛴 적이 있는 투수 (이적 선수 포함)")
    cand = allp
    if term:
        cand = cand[cand["player_name"].str.contains(term, regex=False)]
    if team3 != "전체 구단":
        cand = cand[cand["team_name"].str.contains(team3, regex=False)]
    if cand.empty:
        st.warning("조건에 맞는 투수 없음 · 검색어나 구단 변경 필요")
        return
    def season_label(i):
        r = cand.iloc[i]
        bn = "" if pd.isna(r["bn"]) else f" #{r['bn']}"
        span = f"{r['first_s']}" if r["first_s"] == r["last_s"] else f"{r['first_s']}–{r['last_s']}"
        return f"{r['player_name']}{bn} · {r['team_name'].replace(',', '→')} · {span}"

    pick3 = f2.selectbox(f"선수 ({len(cand)}명)", range(len(cand)), key=f"pick3_{term}_{team3}",
                         format_func=season_label)
    pid = cand.iloc[pick3]["player_id"]
    sea = q("""SELECT w.season_id AS 시즌,
                      (SELECT STRING_AGG(team_name, ',' ORDER BY d) FROM (
                           SELECT t2.team_name, MIN(w2.game_date) AS d
                           FROM V_APPEARANCE_WORKLOAD w2 JOIN TEAM t2 USING (team_id)
                           WHERE w2.player_id = w.player_id AND w2.season_id = w.season_id
                           GROUP BY t2.team_name) x) AS 구단,      -- 시즌 중 이적은 날짜 순
                      COUNT(*) AS 경기, SUM(CASE WHEN w.appearance_type = '선발' THEN 1 ELSE 0 END) AS 선발,
                      SUM(w.pitch_count) AS 투구수, SUM(w.outs_recorded) AS outs,
                      SUM(w.workload_index) AS 혹사지수,
                      COUNT(DISTINCT CASE WHEN w.consecutive_days = 2 THEN w.game_date END) AS "2연투",
                      ROUND(SUM(w.hits_allowed) * 1.0 / NULLIF(SUM(w.at_bats), 0), 3) AS 피안타율,
                      ROUND(SUM(w.strikeouts) * 27.0 / NULLIF(SUM(w.outs_recorded), 0), 2) AS "9이닝당 삼진",
                      ROUND(SUM(w.walks_hbp) * 27.0 / NULLIF(SUM(w.outs_recorded), 0), 2) AS "9이닝당 볼넷·사구",
                      ROUND((SUM(w.hits_allowed) + SUM(w.walks_hbp)) * 3.0 / NULLIF(SUM(w.outs_recorded), 0), 2)
                        AS "이닝당 출루"
               FROM V_APPEARANCE_WORKLOAD w JOIN TEAM t USING (team_id)
               WHERE w.player_id = ? GROUP BY w.season_id, w.player_id ORDER BY w.season_id""", (pid,))
    era = q("""SELECT ps.season_id AS 시즌,
                      ROUND(SUM(o.earned_runs_official) * 27.0 / NULLIF(SUM(o.outs_official), 0), 2)
                        AS "ERA",   -- 따옴표: PostgreSQL은 따옴표 없는 이름을 소문자(era)로 바꿈
                      SUM(o.wins_official) AS 승, SUM(o.losses_official) AS 패,
                      SUM(o.holds_official) AS 홀드, SUM(o.saves_official) AS 세이브
               FROM SEASON_STATS_OFFICIAL o JOIN PLAYER_SEASON ps USING (player_season_id)
               WHERE ps.player_id = ? GROUP BY ps.season_id""", (pid,))
    sea = sea.merge(era, on="시즌", how="left")
    sea["이닝"] = innings(sea["outs"])
    sea["시즌"] = sea["시즌"].astype(str)
    # 시즌·구단별 혹사지수 (이적한 시즌은 구단별로 나눠 쌓음) → 당시 소속 구단 색
    by_team = q("""SELECT w.season_id AS 시즌, t.team_name, COUNT(*) AS 경기,
                          SUM(w.workload_index) AS 혹사지수
                   FROM V_APPEARANCE_WORKLOAD w JOIN TEAM t USING (team_id)
                   WHERE w.player_id = ? GROUP BY w.season_id, t.team_name""", (pid,))
    by_team["시즌"] = by_team["시즌"].astype(str)
    by_team["구단"] = by_team["team_name"].map(TEAM_SHORT)
    main_team = (by_team.sort_values("경기").groupby("시즌")["구단"].last())   # 그 시즌 주 소속 구단
    sea["주구단"] = sea["시즌"].map(main_team)
    team_scale = alt.Scale(domain=list(TEAM_SHORT.values()), range=list(TEAM_COLOR.values()))

    # 프로필 카드: 통산(데이터 기간) 기록 요약 · 아바타는 가장 최근 시즌 주 소속 구단색
    me = allp[allp["player_id"] == pid].iloc[0]
    last_short = main_team.loc[sea["시즌"].iloc[-1]]
    last_team = next(t for t, sh in TEAM_SHORT.items() if sh == last_short)
    tops = q("""SELECT season_id FROM (
                    SELECT season_id, player_id,
                           RANK() OVER (PARTITION BY season_id ORDER BY season_workload DESC) AS r
                    FROM V_PLAYER_SEASON_SUMMARY) x WHERE r = 1 AND player_id = ?""", (pid,))["season_id"]
    car = q("""SELECT SUM(o.earned_runs_official) AS er, SUM(o.outs_official) AS outs
               FROM SEASON_STATS_OFFICIAL o JOIN PLAYER_SEASON ps USING (player_season_id)
               WHERE ps.player_id = ?""", (pid,)).iloc[0]
    car_era = "—" if not car["outs"] else f"{car['er'] * 27 / car['outs']:.2f}"
    best = sea.loc[sea["혹사지수"].idxmax()]
    outs_all = int(sea["outs"].sum())
    name = me["player_name"] + ("" if pd.isna(me["bn"]) else f" #{me['bn']}")
    flow = " → ".join(dict.fromkeys(                        # 소속 구단 흐름 (로고 + 구단명)
        f'{small_logo(t)}<b style="color:{TEAM_COLOR.get(t, "#888")}">{t}</b>'
        for t in me["team_name"].split(",")))
    badge = (f' · <span class="klvl" style="background:#fde2e1">🔴 {", ".join(map(str, tops))} 시즌 혹사지수 1위</span>'
             if len(tops) else "")
    span = (sea["시즌"].iloc[0] if len(sea) == 1 else f"{sea['시즌'].iloc[0]}–{sea['시즌'].iloc[-1]}")
    items = [("시즌", f"{len(sea)}시즌 ({span})"),
             ("통산 ERA", car_era), ("등판", f"{int(sea['경기'].sum())}경기"),
             ("이닝", f"{outs_all // 3}{['', ' 1/3', ' 2/3'][outs_all % 3]}"),
             ("투구 수", f"{int(sea['투구수'].sum()):,}"),
             ("누적 혹사지수", f"{int(sea['혹사지수'].sum()):,}"),
             ("최고 혹사 시즌", f"{best['시즌']} ({int(best['혹사지수']):,})"),
             ("2연투", f"{int(sea['2연투'].sum())}회")]
    # 다른 화면과 같은 프로필 카드: 팀 색 띠 + 아바타·이름 위쪽 정렬
    # 프로필 카드: [사진] [이름·소속] [기록 표] 가로 배치
    pcol = TEAM_COLOR.get(last_team, "#888")
    grid_html = stat_grid(items).replace('class="kgrid"',
                                         'class="kgrid" style="grid-template-columns:repeat(4,max-content);gap:8px 34px"')
    html(st, f'<div class="prof seasonprof"><div class="top" style="background:{pcol};padding-left:18px">'
             f'선수 프로필 · 데이터 기간 통산</div><div class="row" style="align-items:flex-start">'
             f'<div class="av">{pitcher_svg(pcol, tired=len(tops) > 0)}</div>'
             f'<div class="info" style="flex:0 0 auto;max-width:260px"><div class="nm">{name}</div>'
             f'<div class="sub">{flow}{badge}</div></div>'
             f'<div style="flex:1;padding-top:14px;border-left:1px solid #f0f0f0;padding-left:24px">{grid_html}</div>'
             f'</div></div>')
    st.write("")

    c1, c2 = st.columns(2)
    c1.markdown("**시즌별 혹사지수** (막대 색 = 당시 소속 구단)")
    show(c1, alt.layer(
        alt.Chart(by_team).mark_bar(size=46, stroke="#fff", strokeWidth=1).encode(
            x=ax_x("시즌:O"), y=ax_y("혹사지수:Q", stack="zero"),
            color=alt.Color("구단:N", scale=team_scale, title=None,
                            legend=alt.Legend(orient="top", direction="horizontal")),
            order=alt.Order("경기:Q", sort="descending"),
            tooltip=[alt.Tooltip("시즌:O"), alt.Tooltip("team_name:N", title="구단"),
                     alt.Tooltip("경기:Q", title="등판"),
                     alt.Tooltip("혹사지수:Q", format=",")]),
        alt.Chart(sea).mark_text(dy=-9, fontSize=13, fontWeight="bold", color="#444").encode(
            x=ax_x("시즌:O"), y=ax_y("혹사지수:Q"), text=alt.Text("혹사지수:Q", format=",")),
    ), height=300)

    perf = "ERA"
    c2.markdown("**시즌별 ERA** (점 색 = 당시 주 소속 구단, 낮을수록 좋음)")
    base = alt.Chart(sea.dropna(subset=[perf])).encode(
        x=ax_x("시즌:O"), y=ax_y(f"{perf}:Q", scale=alt.Scale(zero=False, padding=20)))
    if sea["ERA"].isna().all():
        c2.info("기록실 ERA 없음")
    else:
        show(c2, alt.layer(
            base.mark_line(color="#c9ced6", strokeWidth=3),
            base.mark_point(filled=True, size=130, opacity=1).encode(
                color=alt.Color("주구단:N", scale=team_scale, legend=None),
                tooltip=[alt.Tooltip("시즌:O"), alt.Tooltip("구단:N"),
                         alt.Tooltip(f"{perf}:Q", format=".2f")]),
            base.mark_text(dy=-15, fontSize=13, fontWeight="bold").encode(
                text=alt.Text(f"{perf}:Q", format=".2f"),
                color=alt.Color("주구단:N", scale=team_scale, legend=None)),
        ), height=300)
    if (by_team.groupby("시즌").size() > 1).any():
        st.caption("시즌 중 이적한 해는 막대를 구단별로 나눠 표시 · ERA는 기록실 기준 이적 전후 합산 시즌 기록")
    # 단계: 그 시즌 리그 전체 기준(상·중·하위 ⅓ 경계값)에 이 선수의 시즌 합계를 대어 판정
    #       (이적한 시즌도 두 구단 기록을 합친 값으로 한 번만 판정)
    cut = q("""SELECT season_id,
                      MIN(CASE WHEN workload_level = '보통' THEN season_workload END) AS mid,
                      MIN(CASE WHEN workload_level = '높음' THEN season_workload END) AS high
               FROM V_WORKLOAD_LEVEL GROUP BY season_id""")
    cut["시즌"] = cut["season_id"].astype(str)
    sea = sea.merge(cut[["시즌", "mid", "high"]], on="시즌", how="left")
    sea["단계"] = [LEVEL_ICON["높음"] if w >= h else LEVEL_ICON["보통"] if w >= m else LEVEL_ICON["낮음"]
                 for w, m, h in zip(sea["혹사지수"], sea["mid"], sea["high"])]
    sea["평균 가중치"] = (sea["혹사지수"] / sea["투구수"]).round(2)
    # 왼쪽 = 부담 지표, 오른쪽 = 성적 지표
    tbl = sea[["시즌", "구단", "경기", "선발", "이닝", "투구수", "2연투", "혹사지수", "단계", "평균 가중치",
               "ERA", "승", "패", "홀드", "세이브", "피안타율", "이닝당 출루", "9이닝당 삼진",
               "9이닝당 볼넷·사구"]].copy()
    tbl["구단"] = tbl["구단"].str.replace(",", " → ")
    lv = tbl["단계"]
    # 막대 길이 기준 = 2023~2026 전체 시즌 중 최고 혹사지수 → 시즌끼리 길이 비교 가능
    all_max = int(q("SELECT MAX(season_workload) AS m FROM V_PLAYER_SEASON_SUMMARY")["m"][0])
    bar = lambda v: workload_bar(v, top=all_max)
    if not ALIGN_OK:   # 정렬 옵션이 없는 버전: 글자로 바꿔 왼쪽 정렬
        tbl["혹사지수"] = tbl["혹사지수"].map(bar)
    styled = (tbl.style
              .apply(lambda col: [f"color: {LEVEL_FG.get(lv[i], '')}; background-color: "
                                  f"{LEVEL_BG.get(lv[i], '')}; font-weight: 700" for i in col.index],
                     subset=["혹사지수"])
              .map(lambda v: f"background-color: {LEVEL_BG.get(v, '')}", subset=["단계"]))
    if ALIGN_OK:
        styled = styled.format(bar, subset=["혹사지수"])
    st.dataframe(styled,
                 column_config={"혹사지수": COL_CFG["혹사지수"],
                                "투구수": st.column_config.NumberColumn(format="localized"),
                                "ERA": st.column_config.NumberColumn(format="%.2f"),
                                "피안타율": st.column_config.NumberColumn(format="%.3f"),
                                "평균 가중치": st.column_config.NumberColumn(format="×%.2f",
                                                                        help="혹사지수 ÷ 투구 수 (연투로 몰아 던진 정도)"),
                                "이닝당 출루": st.column_config.NumberColumn(
                                    format="%.2f", help="(피안타 + 볼넷 + 사구) ÷ 이닝 · WHIP과 비슷하지만 사구 포함"),
                                "9이닝당 삼진": st.column_config.NumberColumn(format="%.2f"),
                                "9이닝당 볼넷·사구": st.column_config.NumberColumn(
                                    format="%.2f", help="데이터에서 볼넷과 몸에 맞는 공이 합쳐져 있음"),
                                "단계": st.column_config.Column(
                                    "단계", help="그 시즌 리그 전체 투수 중 상·중·하위 ⅓")},
                 hide_index=True, width="stretch")
    st.caption("ERA·승·패·홀드·세이브는 KBO 기록실 기준으로 기록이 없는 시즌은 공란으로 표기 · "
               "나머지 지표는 투구 데이터로 계산")

# ── ④ 팀별 혹사지수 비교 ─────────────────────────────────────────────
def page_teams():
    st.subheader("팀별 등판 부담")
    team_df["short"] = team_df["team_name"].map(TEAM_SHORT)

    def team_bar(col, title, fmt=",", zero=True):
        # 값이 높은 구단부터 왼쪽에 (레이어 차트에서도 확실히 적용되도록 순서를 직접 지정)
        order = team_df.sort_values(col, ascending=False)["short"].tolist()
        base = alt.Chart(team_df).encode(
            x=ax_x("short:N", sort=order),
            y=ax_y(f"{col}:Q", scale=alt.Scale(zero=zero)))
        return alt.layer(
            base.mark_bar(size=26, cornerRadiusTopLeft=5, cornerRadiusTopRight=5).encode(
                color=alt.Color("short:N", legend=None, scale=SHORT_SCALE),
                tooltip=[alt.Tooltip("team_name:N", title="구단"),
                         alt.Tooltip(f"{col}:Q", title=title, format=fmt)]),
            base.mark_text(dy=-8, fontSize=11, color="#555").encode(
                text=alt.Text(f"{col}:Q", format=fmt)),
        )

    c1, c2 = st.columns(2)
    c1.markdown("**경기당 불펜 혹사지수** (얼마나 많이 · 구원 등판만)")
    show(c1, team_bar("bp_per_game", "경기당 불펜 혹사지수"), height=320)
    c2.markdown("**불펜 평균 가중치** (얼마나 연투로 몰아 썼나)")
    show(c2, team_bar("bp_weight", "평균 가중치", fmt=".2f", zero=False), height=320)
    team_df["승무패"] = [f"{int(w)}-{int(d)}-{int(l)}" for w, d, l
                        in zip(team_df["wins"], team_df["draws"], team_df["losses"])]
    tdf = team_df[["team_name", "final_rank", "승무패", "bp_per_game", "bp_weight", "bullpen_workload",
                   "bullpen_pitches", "back_to_back", "three_plus", "pitchers_used", "team_workload"]].rename(
        columns={"team_name": "구단", "final_rank": "정규시즌 순위", "pitchers_used": "기용 투수", "pitches": "투구 수",
                 "bullpen_pitches": "불펜 투구 수", "team_workload": "팀 혹사지수",
                 "bullpen_workload": "불펜 혹사지수 합계", "back_to_back": "2연투", "three_plus": "3연투+",
                 "bp_per_game": "경기당 불펜 혹사지수", "bp_weight": "불펜 평균 가중치"})
    st.dataframe(tdf.style.map(lambda v: f"color: {TEAM_COLOR.get(v, '')}; font-weight: 600",
                               subset=["구단"]),
        column_config={c: st.column_config.NumberColumn(format="localized")
                       for c in ["불펜 투구 수", "팀 혹사지수", "불펜 혹사지수 합계", "경기당 불펜 혹사지수"]}
                      | {"불펜 평균 가중치": st.column_config.NumberColumn(format="×%.2f",
                                                                   help="불펜 혹사지수 ÷ 불펜 투구 수")}
                      | {"정규시즌 순위": st.column_config.NumberColumn(format="%d위"),
                         "승무패": st.column_config.Column("승-무-패")},
        hide_index=True, width="stretch")

    # 부담 단계별 투구 수: 팀 투구를 던진 투수의 시즌 단계(높음·보통·낮음)별로 나눔
    c1, c2 = st.columns([3, 2])
    c1.markdown("**부담 단계별 투구 수** (팀 투구 중 단계별 투수가 던진 비중)")
    scope = c2.radio("범위", ["구원 등판만", "전체 등판"], horizontal=True, key="lv_scope",
                     label_visibility="collapsed")
    lv_map = summary.drop_duplicates("player_id").set_index("player_id")["level"]
    ap = q(f"""SELECT team_id, player_id, SUM(pitch_count) AS p
              FROM V_APPEARANCE_WORKLOAD WHERE season_id = ?
              {"AND appearance_type = '구원'" if scope == "구원 등판만" else ""}
              GROUP BY team_id, player_id""", (season,))
    ap["level"] = ap["player_id"].map(lv_map)
    lvp = ap.dropna(subset=["level"]).groupby(["team_id", "level"], as_index=False)["p"].sum()
    lvp["team_name"] = lvp["team_id"].map({v: k for k, v in TEAM_CODE.items()})
    lvp["short"] = lvp["team_name"].map(TEAM_SHORT)
    lvp["share"] = lvp["p"] / lvp.groupby("team_id")["p"].transform("sum")
    lvp["단계"] = lvp["level"].str.split().str[-1]
    lvp["ord"] = lvp["단계"].map({"높음": 0, "보통": 1, "낮음": 2})
    hi = (lvp[lvp["단계"] == "높음"].set_index("short")["share"]
          .reindex(lvp["short"].unique()).fillna(0).sort_values(ascending=False))
    show(st, alt.Chart(lvp).mark_bar(size=22).encode(
        y=alt.Y("short:N", sort=hi.index.tolist(), title=None,
                axis=alt.Axis(labelFontSize=12, labelColor="#555", ticks=False, domain=False)),
        x=alt.X("share:Q", stack="normalize", title=None,
                axis=alt.Axis(format="%", labelColor="#999", grid=False, domain=False, ticks=False)),
        color=alt.Color("단계:N", scale=alt.Scale(domain=["높음", "보통", "낮음"],
                                                   range=[LEVEL_FG["🔴 높음"], LEVEL_FG["🟡 보통"],
                                                          LEVEL_FG["🟢 낮음"]]),
                        legend=alt.Legend(orient="top", title=None)),
        order=alt.Order("ord:Q"),
        tooltip=[alt.Tooltip("team_name:N", title="구단"), alt.Tooltip("단계:N"),
                 alt.Tooltip("p:Q", title="투구 수", format=","),
                 alt.Tooltip("share:Q", title="비중", format=".1%")]), height=340)
    st.caption("투수 단계는 시즌 혹사지수 기준 · 높음 단계 비중이 큰 구단 순 · 전체 등판은 선발 투구가 대부분이라 높음 비중이 커짐")

    c1, c2 = st.columns([3, 2])
    c1.markdown("**시즌별 경기당 불펜 혹사지수 추이**")
    focus = c2.selectbox("강조할 구단", ["(없음)"] + TEAM_ORDER, key="focus")
    trend = q("""SELECT season_id, t.team_name,
                        ROUND(SUM(CASE WHEN appearance_type = '구원' THEN workload_index END) * 1.0
                              / COUNT(DISTINCT game_id), 0) AS v
                 FROM V_APPEARANCE_WORKLOAD JOIN TEAM t USING (team_id)
                 GROUP BY season_id, t.team_name""")
    trend["시즌"] = trend["season_id"].astype(str)
    trend["short"] = trend["team_name"].map(TEAM_SHORT)
    trend["focus"] = (trend["team_name"] == focus) | (focus == "(없음)")
    show(st, alt.Chart(trend).mark_line(point=alt.OverlayMarkDef(filled=True, size=70)).encode(
        x=ax_x("시즌:O"),
        y=ax_y("v:Q", "경기당 불펜 혹사지수", scale=alt.Scale(zero=False)),
        color=alt.Color("short:N", title=None, scale=SHORT_SCALE,
                        legend=alt.Legend(orient="right")),
        opacity=alt.condition("datum.focus", alt.value(1), alt.value(0.15)),
        strokeWidth=alt.condition("datum.focus", alt.value(3.5), alt.value(1.5)),
        tooltip=[alt.Tooltip("team_name:N", title="구단"), alt.Tooltip("시즌:O", title="시즌"),
                 alt.Tooltip("v:Q", title="경기당 불펜 혹사지수", format=",")]), height=360)

# ── ⑤ 두 투수 비교 ───────────────────────────────────────────────────
def page_compare():
    st.subheader("두 투수 비교")
    st.caption("평균자책점만으로 보이지 않는 등판 부담 비교")
    pool = summary.sort_values("season_workload", ascending=False).reset_index(drop=True)
    c1, c2 = st.columns(2)
    ra = search_pitcher(c1, "A", pool, 0, "투수 A")
    rb = search_pitcher(c2, "B", pool, min(1, len(pool) - 1), "투수 B")
    # 두 카드 항상 나란히 (노트북 폭에서도 칸이 넘치지 않게 촘촘히)
    html(st, f'<div class="cardrow keep tight" style="grid-template-columns:1fr 1fr">'
             f'{pitcher_card(ra, "투수 A", number="A", avatar=84)}'
             f'{pitcher_card(rb, "투수 B", number="B", avatar=84)}</div>')

    def facts(r):
        return {"구단 / 보직": f"{r['team_name']} / {r['role']}",
                "ERA": "-" if pd.isna(r["era_official"]) else f"{r['era_official']:.2f}",
                "승 – 패 / 홀드 / 세이브": (f"{int(r['w_off'])}승 {int(r['l_off'])}패 / {int(r['h_off'])}홀드 / "
                                           f"{int(r['s_off'])}세이브") if pd.notna(r.get("w_off")) else "-",
                "피안타율": "-" if pd.isna(r["opp_avg"]) else f"{r['opp_avg']:.3f}".lstrip("0"),
                "이닝당 출루 (피안타+볼넷+사구)": "-" if pd.isna(r["onbase_ip"]) else f"{r['onbase_ip']:.2f}",
                "9이닝당 삼진": "-" if pd.isna(r["k9"]) else f"{r['k9']:.2f}",
                "9이닝당 볼넷·사구": "-" if pd.isna(r["bb9"]) else f"{r['bb9']:.2f}",
                "등판 경기 수": f"{int(r['games'])}경기",
                "투구 이닝": f"{r['innings_text']}이닝",
                "누적 투구 수": f"{int(r['pitches']):,}구",
                "등판당 평균 투구 수": f"{r['avg_pitches']:.2f}구",
                "2연투": f"{int(r['back_to_back'])}회",
                "3연투 이상": f"{int(r['three_plus'])}회",
                "평균 가중치": f"×{r['avg_weight']:.2f}",
                "혹사지수": f"{int(r['season_workload']):,} ({r['level']})"}

    cmp = pd.DataFrame({"항목": list(facts(ra)), f"A · {ra['player_name']}": facts(ra).values(),
                        f"B · {rb['player_name']}": facts(rb).values()})
    st.dataframe(cmp, hide_index=True, width="stretch", height=len(cmp) * 35 + 40)   # 항목 전부 표시

    both = q("""SELECT player_season_id, game_date, SUM(workload_index) AS w
                FROM V_APPEARANCE_WORKLOAD WHERE player_season_id IN (?, ?)
                GROUP BY player_season_id, game_date ORDER BY game_date""",
             (int(ra["player_season_id"]), int(rb["player_season_id"])))
    names = {int(ra["player_season_id"]): f"A · {ra['player_name']}",
             int(rb["player_season_id"]): f"B · {rb['player_name']}"}
    both["투수"] = both["player_season_id"].map(names)
    ca, cb = TEAM_COLOR.get(ra["team_name"], "#4c78a8"), TEAM_COLOR.get(rb["team_name"], "#f58518")
    pair_colors = [ca, cb if cb != ca else "#9e9e9e"]   # 같은 구단이면 B는 회색
    both["누적 혹사지수"] = both.groupby("player_season_id")["w"].cumsum()
    both["날짜"] = pd.to_datetime(both["game_date"])
    st.markdown("**시즌 누적 혹사지수**")
    show(st, alt.Chart(both).mark_line(interpolate="step-after", strokeWidth=3).encode(
        x=ax_x("날짜:T", axis={"format": "%-m월", "tickCount": "month"}),
        y=ax_y("누적 혹사지수:Q"),
        color=alt.Color("투수:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=[names[k] for k in names], range=pair_colors)),
        tooltip=[alt.Tooltip("날짜:T", title="날짜", format="%Y-%m-%d"), "투수:N",
                 alt.Tooltip("누적 혹사지수:Q", format=",")]), height=320)

# ── ⑥ 데이터 관리 (경기·등판 기록 추가·삭제 → 실시간 반영) ─────────────
APP_COLS = ["appearance_id", "player_season_id", "game_id", "appearance_type", "pitch_count",
            "outs_recorded", "batters_faced", "at_bats", "hits_allowed", "walks_hbp",
            "strikeouts", "runs_allowed"]
NO_STATS = {"w": 0, "g": 0, "rk": None}


def pitcher_stats(ps_id):
    """선수-시즌의 지금 혹사지수·그 시즌 리그 순위·등판 수 (캐시 없이)"""
    if ps_id is None:
        return NO_STATS
    rows = live("""SELECT season_workload, games, rk FROM (
                       SELECT player_season_id, season_workload, games,
                              RANK() OVER (ORDER BY season_workload DESC) AS rk
                       FROM V_PLAYER_SEASON_SUMMARY
                       WHERE season_id = (SELECT season_id FROM PLAYER_SEASON WHERE player_season_id = ?)) x
                   WHERE player_season_id = ?""", (ps_id, ps_id))
    if not rows:                                         # 등판 기록이 하나도 없음
        return NO_STATS
    r = rows[0]
    return {"w": int(r["season_workload"]), "g": int(r["games"]), "rk": int(r["rk"])}


def change_text(before, after):
    rk = lambda s: "순위 없음" if s["rk"] is None else f"{s['rk']}위"
    dw = after["w"] - before["w"]
    return (f"혹사지수 **{before['w']:,} → {after['w']:,}** ({dw:+,}) · "
            f"리그 순위 **{rk(before)} → {rk(after)}** · 등판 **{before['g']} → {after['g']}경기**")


def do_write(action, ps_before, label, undo=None, ps_after=None):
    """쓰기 실행 → 변경 전후·되돌리기 정보를 기록해 두고 화면 새로 그리기
    ps_after: 쓰기 결과에서 '변경 후' 투수(선수-시즌)를 찾는 함수 (새 시즌이면 쓰기 뒤에 생김)"""
    before = pitcher_stats(ps_before)
    st.session_state["m_nonce"] = st.session_state.get("m_nonce", 0) + 1   # 확인 체크박스 등 초기화
    try:
        out = action()
    except Exception as e:                               # 제약 위반 등 → 전부 취소(rollback), 저장 안 됨
        st.session_state["manage_msg"] = {"error": db_error_text(e)}
        st.rerun()
    st.session_state["manage_msg"] = {"label": label, "before": before,
                                      "ps_id": ps_after(out) if ps_after else ps_before,
                                      "undo": undo(out) if undo else None}
    st.rerun()


def add_record(ex, player_id, team_id, game, rec):
    """등판 1건 추가 (트랜잭션 안에서 순서대로)
    새 경기면: SEASON(없으면 생성) → GAME → PLAYER_SEASON(없으면 생성) → APPEARANCE"""
    made = {"season": None, "game": None, "ps": None}
    if game["new"]:
        sid = game["date"].year
        if ex("INSERT INTO SEASON (season_id, season_year) VALUES (?, ?) ON CONFLICT DO NOTHING",
              (sid, sid)).rowcount:
            made["season"] = sid
        gid = ex("""SELECT game_id FROM GAME WHERE game_date = ? AND home_team_id = ?
                    AND away_team_id = ? AND game_number = ?""",
                 (game["date"], game["home"], game["away"], game["no"])).scalar()
        if gid is None:                                  # 같은 날·같은 팀·같은 차수 경기가 없으면 새로 생성
            gid = f"{game['date']:%Y%m%d}_{game['home']}_{game['away']}_{game['no']}"
            ex("""INSERT INTO GAME (game_id, game_date, season_id, home_team_id, away_team_id,
                                    game_number, home_score, away_score)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
               (gid, game["date"], sid, game["home"], game["away"], game["no"],
                game["home_score"], game["away_score"]))
            made["game"] = gid
    else:
        gid, sid = game["game_id"], game["season_id"]
    psid = ex("""INSERT INTO PLAYER_SEASON (player_id, team_id, season_id) VALUES (?, ?, ?)
                 ON CONFLICT (player_id, team_id, season_id) DO NOTHING
                 RETURNING player_season_id""", (player_id, team_id, sid)).scalar()
    if psid is not None:
        made["ps"] = psid                                # 이 시즌 첫 등판 → 선수-시즌 새로 생성
    else:
        psid = ex("SELECT player_season_id FROM PLAYER_SEASON WHERE player_id = ? AND team_id = ? AND season_id = ?",
                  (player_id, team_id, sid)).scalar()
    app_id = ex(f"INSERT INTO APPEARANCE ({', '.join(APP_COLS[1:])}) "
                f"VALUES ({', '.join('?' * (len(APP_COLS) - 1))}) RETURNING appearance_id",
                (psid, gid, *rec)).scalar()
    return {"app_id": app_id, "psid": psid, **made}


def undo_add(ex, info):
    """추가 되돌리기: 등판 삭제 + 이번에 새로 만든 경기·선수-시즌·시즌도 (다른 기록이 없을 때만) 삭제"""
    ex("DELETE FROM APPEARANCE WHERE appearance_id = ?", (info["app_id"],))
    if info["game"]:
        ex("""DELETE FROM GAME g WHERE game_id = ?
              AND NOT EXISTS (SELECT 1 FROM APPEARANCE a WHERE a.game_id = g.game_id)""", (info["game"],))
    if info["ps"]:
        ex("""DELETE FROM PLAYER_SEASON ps WHERE player_season_id = ?
              AND NOT EXISTS (SELECT 1 FROM APPEARANCE a WHERE a.player_season_id = ps.player_season_id)
              AND NOT EXISTS (SELECT 1 FROM SEASON_STATS_OFFICIAL o
                              WHERE o.player_season_id = ps.player_season_id)""", (info["ps"],))
    if info["season"]:
        ex("""DELETE FROM SEASON s WHERE season_id = ?
              AND NOT EXISTS (SELECT 1 FROM GAME g WHERE g.season_id = s.season_id)
              AND NOT EXISTS (SELECT 1 FROM PLAYER_SEASON ps WHERE ps.season_id = s.season_id)""",
           (info["season"],))


def page_manage():
    st.subheader("데이터 관리")
    st.caption("경기·등판 기록을 DB 서버(Supabase)에 직접 추가·삭제 · 저장 즉시 모든 화면의 혹사지수·순위가 다시 계산됨")

    # 직전 작업 결과 (변경 전 → 후, 되돌리기)
    msg = st.session_state.get("manage_msg")          # 다음 작업 전까지 유지 (되돌리기 버튼이 눌릴 수 있게)
    if msg:
        box = st.container(border=True)
        if "error" in msg:
            box.error(msg["error"], icon=":material/block:")
        else:
            box.success(f"{msg['label']} 완료", icon=":material/check_circle:")
            box.markdown(change_text(msg["before"], pitcher_stats(msg["ps_id"])))
        b1, b2, _ = box.columns([1, 1, 4])
        if b2.button("닫기", icon=":material/close:", key="msg_close", width="stretch"):
            del st.session_state["manage_msg"]
            st.rerun()
        if msg.get("undo") and b1.button("되돌리기", icon=":material/undo:", key="undo_btn", width="stretch"):
            kind, val = msg["undo"]
            if kind == "undo_add":                        # 방금 추가한 기록(과 새로 생긴 경기·시즌) 삭제
                act = lambda: tx(lambda ex: undo_add(ex, val))
            else:                                         # 방금 삭제한 기록 다시 넣기 (같은 ID)
                act = lambda: run(f"INSERT INTO APPEARANCE ({', '.join(APP_COLS)}) "
                                  f"VALUES ({', '.join('?' * len(APP_COLS))})",
                                  [val[c] for c in APP_COLS])
            do_write(act, msg["ps_id"], "되돌리기")

    # ① 투수 선택 (상단 시즌 기준 · 등판 기록이 없는 선수-시즌도 포함)
    c1, c2 = st.columns([1, 2])
    team = c1.selectbox("구단", TEAM_ORDER, key="m_team")
    team_id = TEAM_CODE[team]
    ps = q("""SELECT ps.player_season_id, ps.player_id, p.player_name, ps.back_number,
                     COUNT(a.appearance_id) AS games
              FROM PLAYER_SEASON ps JOIN PLAYER p ON p.player_id = ps.player_id
              LEFT JOIN APPEARANCE a ON a.player_season_id = ps.player_season_id
              WHERE ps.season_id = ? AND ps.team_id = ?
              GROUP BY ps.player_season_id, ps.player_id, p.player_name, ps.back_number
              ORDER BY p.player_name""", (season, team_id))
    if ps.empty:
        st.info(f"{season} 시즌 {team} 투수 없음 · 상단에서 다른 시즌 선택")
        return
    pick = c2.selectbox(f"투수 ({season} 시즌 {len(ps)}명 · 가나다순)", range(len(ps)),
                        key=f"m_p_{season}_{team}",
                        format_func=lambda i: (f"{ps.iloc[i]['player_name']}"
                                               + ("" if pd.isna(ps.iloc[i]["back_number"])
                                                  else f" #{ps.iloc[i]['back_number']}")
                                               + f" · {int(ps.iloc[i]['games'])}경기"))
    ps_id = int(ps.iloc[pick]["player_season_id"])
    player_id = ps.iloc[pick]["player_id"]
    name = ps.iloc[pick]["player_name"]

    now = pitcher_stats(ps_id)
    m1, m2, m3 = st.columns(3)
    m1.metric(f"{season} 혹사지수", f"{now['w']:,}")
    m2.metric("리그 순위", "—" if now["rk"] is None else f"{now['rk']}위")
    m3.metric("등판", f"{now['g']}경기")

    tab_add, tab_del = st.tabs([":material/add_circle: 경기·등판 추가", ":material/delete: 등판 기록 삭제"])

    # ② 추가: 새 경기 입력 또는 기존 경기 선택
    def add_tab():                                       # return이 삭제 탭까지 막지 않도록 함수로 분리
        mode = st.radio("경기", ["새 경기 입력", "기존 경기에서 선택"], horizontal=True, key="m_mode",
                        help="새 경기: 날짜의 연도로 시즌이 정해지고, 그 시즌이 DB에 없으면 함께 생성")
        games = pd.DataFrame()
        if mode == "기존 경기에서 선택":
            games = q("""SELECT g.game_id, g.season_id, g.game_date, g.home_team_id = ? AS is_home,
                                opp.team_name AS opp,
                                EXISTS (SELECT 1 FROM APPEARANCE a
                                        WHERE a.game_id = g.game_id AND a.player_season_id = ?) AS has_app
                         FROM GAME g
                         JOIN TEAM opp ON opp.team_id = CASE WHEN g.home_team_id = ? THEN g.away_team_id
                                                             ELSE g.home_team_id END
                         WHERE g.season_id = ? AND ? IN (g.home_team_id, g.away_team_id)
                         ORDER BY g.game_date DESC, g.game_number DESC""",
                      (team_id, ps_id, team_id, season, team_id))
            if games.empty:
                st.info("이 구단의 경기 기록 없음 · '새 경기 입력' 사용")
                return
            st.caption("'이미 등판'으로 표시된 경기를 고르면 DB의 UNIQUE 제약이 저장을 막음 (무결성 확인용)")

        with st.form("m_add", border=True):
            if mode == "새 경기 입력":
                st.markdown(f"**새 경기** · {team} 기준")
                g = st.columns([1.3, 1.6, 1, 0.9])
                g_date = g[0].date_input("경기 날짜", value=date.today(), format="YYYY-MM-DD")
                opp = g[1].selectbox("상대 구단", [t for t in TEAM_ORDER if t != team])
                where = g[2].radio("홈/원정", ["홈", "원정"], horizontal=True)
                g_no = g[3].number_input("경기 차수", 1, 2, 1, help="더블헤더 2경기째면 2")
                s = st.columns(2)
                my_score = s[0].number_input(f"{team} 점수", 0, 50, value=None, placeholder="경기 전이면 비워 둠")
                opp_score = s[1].number_input("상대 점수", 0, 50, value=None, placeholder="경기 전이면 비워 둠")
            else:
                gi = st.selectbox("경기", range(len(games)),
                                  format_func=lambda i: (f"{games.iloc[i]['game_date']} vs {games.iloc[i]['opp']} "
                                                         f"({'홈' if games.iloc[i]['is_home'] else '원정'})"
                                                         + (" · 이미 등판" if games.iloc[i]["has_app"] else "")))
            st.markdown(f"**{name} 등판 기록**")
            a_type = st.radio("구분", ["구원", "선발"], horizontal=True)
            n = st.columns(4)
            pitch = n[0].number_input("투구 수", 0, 200, 15)
            outs = n[1].number_input("아웃 수 (1이닝 = 3)", 0, 30, 3)
            bf = n[2].number_input("상대 타자", 0, 60, 4)
            ab = n[3].number_input("타수", 0, 60, 4)
            n = st.columns(4)
            hits = n[0].number_input("피안타", 0, 30, 1)
            bb = n[1].number_input("볼넷 + 사구", 0, 30, 0)
            so = n[2].number_input("삼진", 0, 30, 1)
            runs = n[3].number_input("실점", 0, 30, 0)
            submitted = st.form_submit_button("DB에 저장", type="primary", icon=":material/save:")

        if submitted:
            problems = [t for bad, t in [(ab > bf, "타수가 상대 타자 수보다 많음"),
                                         (hits > ab, "피안타가 타수보다 많음")] if bad]
            if mode == "새 경기 입력" and (my_score is None) != (opp_score is None):
                problems.append("점수는 두 팀 모두 입력하거나 모두 비워 둠")
            if problems:                                  # 앱 단계 검사 (DB 제약으로 막을 수 없는 논리 오류)
                st.error(" · ".join(problems), icon=":material/error:")
                return
            if mode == "새 경기 입력":
                opp_id, home = TEAM_CODE[opp], where == "홈"
                game = {"new": True, "date": g_date, "no": g_no,
                        "home": team_id if home else opp_id, "away": opp_id if home else team_id,
                        "home_score": my_score if home else opp_score,
                        "away_score": opp_score if home else my_score}
                sid, label = g_date.year, f"{g_date} vs {opp} ({where})"
            else:
                r = games.iloc[gi]
                game = {"new": False, "game_id": r["game_id"], "season_id": int(r["season_id"])}
                sid, label = int(r["season_id"]), f"{r['game_date']} vs {r['opp']}"
            prev = live("SELECT player_season_id FROM PLAYER_SEASON WHERE player_id = ? AND team_id = ? AND season_id = ?",
                        (player_id, team_id, sid))
            rec = (a_type, pitch, outs, bf, ab, hits, bb, so, runs)
            do_write(lambda: tx(lambda ex: add_record(ex, player_id, team_id, game, rec)),
                     prev[0]["player_season_id"] if prev else None,
                     f"{name} · {label} 등판 추가" + (f" ({sid} 시즌)" if sid != season else ""),
                     undo=lambda info: ("undo_add", info), ps_after=lambda info: info["psid"])

    with tab_add:
        add_tab()

    # ③ 삭제
    with tab_del:
        log = q("""SELECT w.appearance_id, w.game_date AS 등판일, opp.team_name AS 상대,
                          w.appearance_type AS 구분, w.pitch_count AS 투구수, w.outs_recorded,
                          w.days_last7 AS 최근7일등판, w.workload_index AS 혹사지수
                   FROM V_APPEARANCE_WORKLOAD w
                   JOIN GAME g ON g.game_id = w.game_id
                   JOIN TEAM opp ON opp.team_id = CASE WHEN g.home_team_id = w.team_id
                                                       THEN g.away_team_id ELSE g.home_team_id END
                   WHERE w.player_season_id = ?
                   ORDER BY w.game_date DESC, w.appearance_id DESC""", (ps_id,))
        if log.empty:
            st.info("등판 기록 없음 · '경기·등판 추가' 탭에서 입력")
        else:
            log["이닝"] = innings(log["outs_recorded"])
            st.dataframe(log[["등판일", "상대", "구분", "투구수", "이닝", "최근7일등판", "혹사지수"]],
                         hide_index=True, width="stretch", **table_height("m_log", len(log)))
            d1, d2 = st.columns([3, 1], vertical_alignment="bottom")
            sel = d1.selectbox("삭제할 등판", range(len(log)), key=f"m_del_{ps_id}",
                               format_func=lambda i: (f"{log.iloc[i]['등판일']} vs {log.iloc[i]['상대']} · "
                                                      f"{log.iloc[i]['구분']} {int(log.iloc[i]['투구수'])}구 · "
                                                      f"혹사지수 {int(log.iloc[i]['혹사지수'])}"))
            ok = st.checkbox("이 등판 기록을 DB에서 삭제하는 데 동의함",
                             key=f"m_ok_{ps_id}_{st.session_state.get('m_nonce', 0)}")
            if d2.button("삭제", type="primary", icon=":material/delete:", disabled=not ok, width="stretch"):
                app_id = int(log.iloc[sel]["appearance_id"])
                row = live("SELECT * FROM APPEARANCE WHERE appearance_id = ?", (app_id,))[0]
                do_write(lambda: run("DELETE FROM APPEARANCE WHERE appearance_id = ?", (app_id,)),
                         ps_id, f"{name} · {log.iloc[sel]['등판일']} 등판 삭제",
                         undo=lambda _: ("reinsert", row))


# 선택한 기능 화면 실행
PAGES = dict(zip(MENU, [page_team, page_workload, page_season, page_teams, page_compare, page_manage]))
if summary.empty and PAGES[menu] is not page_manage:     # 등판 기록이 없는 시즌 (새로 만든 시즌 등)
    st.info(f"{season} 시즌 등판 기록 없음 · '데이터 관리'에서 입력")
else:
    PAGES[menu]()

st.divider()
st.caption(SOURCE)
