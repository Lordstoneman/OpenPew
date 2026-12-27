# Builds "FreeShow mit Uebersetzung.exe" with icon.ico and puts shortcuts to it on the desktop and in the start menu.
# Windows only lets you pin real programs to the taskbar, not scripts.
# Started by "Create Shortcut.bat". Run it again after moving this folder or changing icon.ico.
$ErrorActionPreference = "Stop"
$name = "FreeShow mit Uebersetzung"
$exe = Join-Path $PSScriptRoot "$name.exe"

try {
	foreach ($file in "start.ps1", "launcher.cs", "icon.ico") {
		if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $file))) { throw "$file is missing in $PSScriptRoot" }
	}

	# The .NET Framework and its C# compiler are part of Windows
	$compiler = "Framework64", "Framework" |
		ForEach-Object { Join-Path $env:SystemRoot "Microsoft.NET\$_\v4.0.30319\csc.exe" } |
		Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
	if (-not $compiler) { throw "The C# compiler of the .NET Framework was not found" }

	$output = & $compiler /nologo /target:winexe /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
		"/win32icon:$(Join-Path $PSScriptRoot 'icon.ico')" "/out:$exe" (Join-Path $PSScriptRoot "launcher.cs")
	if ($LASTEXITCODE -ne 0) { throw "Building the program failed:`n$($output -join "`n")" }

	$shell = New-Object -ComObject WScript.Shell
	foreach ($folder in "Desktop", "Programs") {  # Programs = start menu
		$shortcut = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath($folder)) "$name.lnk"))
		$shortcut.TargetPath = $exe
		$shortcut.Arguments = ""
		$shortcut.WorkingDirectory = $PSScriptRoot
		$shortcut.IconLocation = "$exe,0"
		$shortcut.Description = "Starts FreeShow and connects it to the live translation"
		$shortcut.Save()
	}

	Write-Host "Done. This is now on your desktop and in the start menu: $name" -ForegroundColor Green
	Write-Host "To pin it: start it, then right-click its icon in the taskbar while the small window is open."
} catch {
	Write-Host "That did not work: $_" -ForegroundColor Red
}
Read-Host "Press Enter to close" | Out-Null
