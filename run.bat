@echo off
rem LocalRouter menu: run the stack on this PC (CPU or NVIDIA GPU), stop it, or copy it to the server.
cd /d "%~dp0"
rem Server login and folder stay out of git: deploy.local.ini holds HOST=user@host and DEST=/path
if exist deploy.local.ini for /f "usebackq tokens=1,* delims==" %%a in ("deploy.local.ini") do set "%%a=%%b"
if /i "%~1"=="deploy" goto deploy
if /i "%~1"=="cpu" goto cpu
if /i "%~1"=="gpu" goto gpu
if /i "%~1"=="stop" goto stop

:menu
echo.
echo LocalRouter
echo.
echo   1  Run on this PC, CPU only ^(router, Ollama, every CPU worker^)
echo   2  Run on this PC with an NVIDIA GPU ^(adds the GPU override and GPU workers^)
echo   3  Stop the stack
echo   4  Deploy ^(copy this folder to the server, starts nothing^)
echo   Q  Quit
echo.
choice /c 1234Q /n /m "What do you want to do? "
if errorlevel 5 exit /b 0
if errorlevel 4 goto deploy
if errorlevel 3 goto stop
if errorlevel 2 goto gpu
goto cpu

:cpu
docker compose --profile cpu up -d --build || goto fail
echo Router: http://localhost:29656
pause
exit /b 0

:gpu
docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile cpu --profile gpu up -d --build || goto fail
echo Router: http://localhost:29656
pause
exit /b 0

:stop
docker compose --profile cpu --profile gpu --profile bitnet down || goto fail
pause
exit /b 0

:deploy
if not defined HOST goto nodeploy
if not defined DEST goto nodeploy
cd /d "%~dp0.."
echo Copying LocalRouter to %HOST%:%DEST% ...
ssh %HOST% "mkdir -p %DEST%" || goto fail
rem Local data (database, keys), virtualenv and .env files never leave this machine.
tar -cf - --exclude=.venv --exclude=node_modules --exclude=data --exclude=__pycache__ --exclude=.pytest_cache --exclude=.git --exclude=.env LocalRouter | ssh %HOST% "tar -xf - -C %DEST%" || goto fail

echo Done.
pause
exit /b 0

:fail
echo That failed.
pause
exit /b 1

:nodeploy
echo Create deploy.local.ini in this folder with two lines: HOST=user@host and DEST=/path/on/server
pause
exit /b 1
