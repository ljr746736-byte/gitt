@echo off
setlocal
cd /d "%~dp0"
set "REMOTE=https://github.com/ljr746736-byte/gitt.git"
set "CHECKOUT=%TEMP%\PricePilot-verify-%RANDOM%-%RANDOM%"
if exist "%CHECKOUT%" exit /b 1
curl.exe --proto "=https" --fail --silent --show-error --max-time 15 "https://202.182.104.194:8443/pricing/v1/health" >nul
if errorlevel 1 goto failed
ssh -t root@202.182.104.194 "python3 /opt/pricepilot-managed/service/verify_live.py"
if errorlevel 1 goto failed
git clone --quiet --single-branch --branch windows-updates --filter=blob:none --no-checkout "%REMOTE%" "%CHECKOUT%"
if errorlevel 1 goto failed
git -C "%CHECKOUT%" fetch "%~dp0PricePilot-Release-1.7.8.bundle" refs/heads/ji/shared-service-178
if errorlevel 1 goto failed
git -C "%CHECKOUT%" push origin FETCH_HEAD:refs/heads/windows-updates
if errorlevel 1 goto failed
echo 1.7.8 published. Open PricePilot Settings and check for updates.
exit /b 0
:failed
echo The release could not be verified or published. Check the message above.
exit /b 1
