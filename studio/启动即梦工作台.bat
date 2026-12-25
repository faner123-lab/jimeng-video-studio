@echo off
chcp 65001 >nul
powershell -ExecutionPolicy Bypass -File "%~dp0workbench\start_workbench.ps1" -OpenBrowser
