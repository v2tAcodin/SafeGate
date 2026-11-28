@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0Chay_PPE_Sentinel.bat" --source sample_ppe.mp4
