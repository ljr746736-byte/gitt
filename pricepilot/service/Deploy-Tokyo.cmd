@echo off
setlocal
cd /d "%~dp0"
set "SERVER=root@202.182.104.194"
echo PricePilot - Tokyo server setup
scp "%~dp0PricePilot-Server-1.7.8.tar.gz" "%SERVER%:/root/PricePilot-Server-1.7.8.tar.gz"
if errorlevel 1 goto failed
ssh -t "%SERVER%" "mkdir -p /root/pricepilot-managed-1.7.8 && tar -xzf /root/PricePilot-Server-1.7.8.tar.gz -C /root/pricepilot-managed-1.7.8 && bash /root/pricepilot-managed-1.7.8/service/install.sh"
if errorlevel 1 goto failed
call "%~dp0Publish-After-Check.cmd"
if errorlevel 1 goto failed
echo Tokyo setup and release complete.
pause
exit /b 0
:failed
echo Setup did not finish. Keep this window to see the last message.
pause
exit /b 1
