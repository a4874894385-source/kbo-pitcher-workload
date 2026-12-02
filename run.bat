@echo off
REM 레드라인 피처 실행: 이 파일을 더블클릭하면 브라우저에 화면이 열려요
cd /d "%~dp0"
if exist "C:\ProgramData\anaconda3\python.exe" (
    "C:\ProgramData\anaconda3\python.exe" -m streamlit run app.py
) else (
    python -m streamlit run app.py
)
pause
