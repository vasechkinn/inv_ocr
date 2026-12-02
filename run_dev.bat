@echo off

@REM  if not exist ".env" (
@REM      if exist ".env.example" (
@REM          copy ".env.example" ".env"
@REM      ) else (
@REM          echo .env.example not found
@REM          exit /b 1
@REM      )
@REM  )

@REM  powershell -Command "(Get-Content .env) -replace '^DB_TYPE=.*', 'DB_TYPE=sqlite' | Set-Content .env"

@REM  echo DEBUG: debug version started, database selected: sqlite

@REM  if not exist ".venv" (
@REM      uv venv
@REM  )

@REM  uv sync

@REM  uv run fastapi dev

call "%USERPROFILE%\anaconda3\condabin\conda.bat" activate paddle_gpu
if errorlevel 1 exit /b 1

python -m uvicorn main:app --reload