@echo off
rem Build AION2_VIE.exe with the .NET Framework compiler that ships with Windows.
rem Temporary v1.0.3 packaging: embed only Engine.locres; retain DAT in source.
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
"%CSC%" /nologo /target:winexe /optimize+ /codepage:65001 /out:AION2_VIE.exe /resource:langpack\Engine.locres,vie.locres /reference:System.Windows.Forms.dll /reference:System.Drawing.dll AION2_VIE.cs
if errorlevel 1 exit /b 1
echo Built AION2_VIE.exe
