@echo off
setlocal
cd /d "G:\Meu Drive\seo_concursos\concursos-hotmart"
if not exist "output" mkdir "output"

echo ================================================== >> "output\auto_tiktok.log"
echo [%date% %time%] Iniciando auto_tiktok_studio.py >> "output\auto_tiktok.log"

"C:\Users\Acer\.venvs\concursos-hotmart\Scripts\python.exe" -u "G:\Meu Drive\seo_concursos\concursos-hotmart\auto_tiktok_studio.py" --fetch-media --max 1 --collect-views --push >> "output\auto_tiktok.log" 2>&1
set EXIT_CODE=%ERRORLEVEL%

echo [%date% %time%] Finalizado com codigo %EXIT_CODE% >> "output\auto_tiktok.log"
exit /b %EXIT_CODE%
