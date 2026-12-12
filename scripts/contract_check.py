"""Ручная проверка контракта autolrc на коротком фрагменте.

ffmpeg при необходимости ставится шимом imageio-ffmpeg в `<project>/.bin`
и добавляется в PATH текущего процесса, поэтому дочерний autolrc его видит.

Запуск:
  python -m scripts.contract_check --audio excerpt.wav --lyrics lyrics.txt --outdir tmp/contract
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

from config import PROJECT_ROOT
from utils import ensure_ffmpeg

TIMESTAMP = re.compile(r"\[\d{1,3}:\d{2}(?:\.\d{1,3})?\]")

def validate_outputs(workdir: Path) -> list[str]:
    errors: list[str] = []
    for name in ("lyrics.lrc", "lyrics.json", "lyrics.srt", "lyrics.vtt"):
        if not (workdir / name).exists():
            errors.append(f"нет файла {name}")
    lrc = workdir / "lyrics.lrc"
    if lrc.exists() and not TIMESTAMP.search(lrc.read_text(encoding="utf-8")):
        errors.append("в lyrics.lrc нет таймингов")
    report = workdir / "lyrics.json"
    if report.exists():
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"lyrics.json не JSON: {exc}")
        else:
            if "average_confidence" not in data:
                errors.append("в lyrics.json нет average_confidence")
    return errors

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--audio", type=Path, required=True)
    p.add_argument("--lyrics", type=Path, required=True)
    p.add_argument("--outdir", type=Path, required=True)
    p.add_argument("--lang", default="ru")
    p.add_argument("--model", default="small")
    args = p.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    ensure_ffmpeg(PROJECT_ROOT)
    out = args.outdir / "lyrics.lrc"
    cmd = [sys.executable, "-m", "autolrc", "align",
           "--audio", str(args.audio), "--lyrics", str(args.lyrics),
           "--output", str(out), "--lang", args.lang, "--model", args.model,
           "--device", "auto", "--enhanced-lrc", "--json-report"]
    print(" ".join(cmd))
    cp = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")
    if cp.returncode != 0:
        print(f"autolrc завершился с кодом {cp.returncode}", file=sys.stderr)
        return 1
    errors = validate_outputs(args.outdir)
    for error in errors:
        print(f"ОШИБКА: {error}", file=sys.stderr)
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
