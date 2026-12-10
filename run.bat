@echo off
REM 피치로드 실행 (Python 3.12 필요 · .streamlit\secrets.toml에 DATABASE_URL 설정)
cd /d "%~dp0"
py -3.12 -m streamlit run app.py
pause
