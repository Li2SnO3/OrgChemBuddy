@echo off
chcp 65001 >nul
title OrgChemBuddy 手机服务
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0server-lan.ps1"
pause
