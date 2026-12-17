using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

internal static class KaraokeLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string scripts = Path.Combine(dir, @".venv\Scripts");
        string pythonw = Path.Combine(scripts, "pythonw.exe");
        string python = Path.Combine(scripts, "python.exe");
        string interpreter = File.Exists(pythonw)
            ? pythonw
            : (File.Exists(python) ? python : null);
        if (interpreter == null)
        {
            MessageBox.Show(
                "Не найдено окружение .venv.\n\nУстановите зависимости по инструкции из README:\n  py -3.12 -m venv .venv\n  .\\.venv\\Scripts\\pip install -r requirements.txt",
                "Караоке",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 1;
        }
        string app = Path.Combine(dir, "app.py");
        if (!File.Exists(app))
        {
            MessageBox.Show(
                "Не найден файл app.py рядом с Караоке.exe.",
                "Караоке",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 1;
        }
        var start = new ProcessStartInfo
        {
            FileName = interpreter,
            Arguments = "\"" + app + "\"",
            WorkingDirectory = dir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        try
        {
            Process.Start(start);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Не удалось запустить приложение:\n" + ex.Message,
                "Караоке",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }
}
