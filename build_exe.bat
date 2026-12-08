@echo off
REM Build a standalone Windows app into dist\PDFSmith\PDFSmith.exe
cd /d "%~dp0"
call .venv\Scripts\activate.bat || (echo Run setup.bat first & exit /b 1)
pip install pyinstaller
pyinstaller --noconfirm --clean --windowed --name PDFSmith ^
  --icon assets\icon.ico ^
  --paths src ^
  --collect-submodules pdfsmith ^
  --collect-data pdfsmith ^
  --add-data "samples;samples" ^
  --collect-all pypdfium2 ^
  --collect-all pypdfium2_raw ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all pyhanko ^
  launcher.py || exit /b 1
echo.
echo Built: dist\PDFSmith\PDFSmith.exe
pause
