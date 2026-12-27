// Small program that can be pinned to the taskbar. It runs start.ps1 from its own folder and shows a small
// window while that is working. Windows can pin any program whose window is open: right-click its taskbar icon.
// Compiled by create-shortcut.ps1 with the C# compiler that is part of Windows.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("FreeShow mit Übersetzung")]
[assembly: AssemblyProduct("FreeShow mit Übersetzung")]
[assembly: AssemblyVersion("1.1.0.0")]

static class Launcher
{
	[STAThread]
	static void Main()
	{
		string folder = AppDomain.CurrentDomain.BaseDirectory;
		string script = Path.Combine(folder, "start.ps1");
		try
		{
			if (!File.Exists(script)) throw new FileNotFoundException("start.ps1 is missing in " + folder);

			ProcessStartInfo info = new ProcessStartInfo();
			info.FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
			info.Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"";
			info.WorkingDirectory = folder;
			info.UseShellExecute = false;
			ShowUntilFinished(Process.Start(info));
		}
		catch (Exception error)
		{
			MessageBox.Show(error.Message, "FreeShow", MessageBoxButtons.OK, MessageBoxIcon.Error);
		}
	}

	static void ShowUntilFinished(Process process)
	{
		Form window = new Form();
		window.Text = "FreeShow mit Übersetzung";
		window.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
		window.ClientSize = new Size(380, 90);
		window.FormBorderStyle = FormBorderStyle.FixedSingle;
		window.MaximizeBox = false;
		window.StartPosition = FormStartPosition.CenterScreen;

		Label label = new Label();
		label.Text = "FreeShow wird gestartet und mit der Übersetzung verbunden …";
		label.Dock = DockStyle.Fill;
		label.TextAlign = ContentAlignment.MiddleCenter;
		window.Controls.Add(label);

		// Closing this window early does not stop start.ps1
		Timer timer = new Timer();
		timer.Interval = 500;
		timer.Tick += delegate { if (process.HasExited) window.Close(); };
		timer.Start();
		Application.Run(window);
	}
}
