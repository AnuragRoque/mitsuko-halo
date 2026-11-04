@echo off
rem Builds halo_capture.dll into the Python package folder.
cd /d "%~dp0"
g++ -O2 -shared -static -static-libgcc -static-libstdc++ -o ..\halo\halo_capture.dll capture.cpp -ld3d11 -ldxgi -luuid
if errorlevel 1 (echo BUILD FAILED & exit /b 1)
echo Built ..\halo\halo_capture.dll
