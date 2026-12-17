@echo off
title Mo Chrome DHTN (Che do Ket noi AI - Port 9229)
echo Dang khoi dong Google Chrome rieng biet cho He thong Dieu hanh tac nghiep (Cong CDP 9229)...
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9229 --user-data-dir="%LOCALAPPDATA%\ChromeDHTN_AI" --ignore-certificate-errors "https://dhtn.dcs.vn/app-view/theme/admin-ex/pages/main.zul"
