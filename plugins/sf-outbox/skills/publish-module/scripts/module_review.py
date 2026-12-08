"""Опись переданного комплекта, просмотр PDF и HTML по журналу публикации."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import urlsplit


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_lesson(lesson):
    folders, files, errors = [], [], []
    for directory, children, names in os.walk(lesson, onerror=lambda error: errors.append(str(error))):
        base = Path(directory)
        children.sort(key=str.casefold)
        for child in children:
            folders.append((base / child).relative_to(lesson).as_posix())
        for name in sorted(names, key=str.casefold):
            source = base / name
            entry = {"path": source.relative_to(lesson).as_posix(), "size": None, "sha256": ""}
            try:
                entry["size"] = source.stat().st_size
                entry["sha256"] = sha256(source)
            except OSError as error:
                errors.append(f"{entry['path']} — {error}")
            files.append(entry)
    return {
        "name": lesson.name, "folders": folders, "files": files, "read_errors": errors,
        "test": "", "coverage": "", "comment": "",
        "drive_url": "", "site_url": "", "site_fields": {},
    }


def text(value):
    return escape(str(value)) if value is not None else ""


def link(url, label):
    if not url:
        return ""
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname:
        return f'<a href="{text(url)}">{text(label)}</a>'
    return text(url)


def table(headers, rows):
    headings = "".join(f'<th scope="col">{text(header)}</th>' for header in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def file_list(lesson, module, project):
    prefix = ""
    if project in {"SF", "DSA"}:
        folder = module if module.casefold().startswith("модуль.") else "Модуль. " + module
        prefix = f'<p><code>{text(folder)} / {project} / {text(lesson["name"])} /</code></p>'
    folders = [f"<li><code>{text(folder)}/</code></li>" for folder in lesson["folders"]]
    files = [
        f'<li><details><summary>{text(item["path"])}</summary><small>SHA-256 '
        f'<code>{text(item["sha256"])}</code></small></details></li>'
        for item in lesson["files"]
    ]
    errors = [f"<li>{text(error)}</li>" for error in lesson.get("read_errors", [])]
    items = folders + files + errors
    return prefix + ("<ul>" + "".join(items) + "</ul>" if items else "Папка пуста")


def make_report(journal):
    sections = [f'<h1>{text(journal["module"])}</h1>']
    sections.append(f'<p>Предложенный проект — {text(journal["proposed_project"]) or "пока не определён"}. '
                    f'Выбор пользователя — {text(journal["confirmed_project"]) or "пока не указан"}.</p>')
    if journal["evidence"]:
        sections.append("<h2>Проект по PDF</h2>")
        sections.append(table(
            ["PDF", "Страница", "Что видно в документе", "Предложение"],
            [[text(item[key]) for key in ("file", "page", "seen", "project")] for item in journal["evidence"]],
        ))
    sections.append("<h2>Уроки и материалы</h2>")
    rows = []
    for lesson in journal["lessons"]:
        fields = "<br>".join(f'<strong>{text(k)}</strong> — {text(v)}'
                              for k, v in lesson["site_fields"].items())
        rows.append([
            text(lesson["name"]), file_list(lesson, journal["module"], journal["confirmed_project"]),
            text(lesson["test"]), text(lesson["coverage"]),
            text(lesson["comment"]), link(lesson["drive_url"], "Папка урока"),
            "<br>".join(part for part in (link(lesson["site_url"], "Карточка урока"), fields) if part),
        ])
    sections.append(table(
        ["Урок", "Структура папок и файлов", "Тест", "Можно ответить по конспекту?",
         "Комментарий к тесту", "Google Диск", "Данные на сайте"], rows,
    ))
    sections.append("<h2>Операции</h2>")
    operation_rows = []
    for event in journal["operations"]:
        result = text(event["result"])
        if event.get("sheet_row_url"):
            result += "<br>" + link(event["sheet_row_url"], "Строка в базе уроков")
        operation_rows.append([text(event["time"]), text(event["lesson"]), text(event["action"]), result])
    sections.append(table(
        ["Время", "Урок", "Действие", "Результат"],
        operation_rows,
    ))
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{text(journal["module"])}</title><style>'
            'body{margin:1.75rem;color:#1d2a35;background:#fff;font:16px/1.45 Inter,Arial,sans-serif}'
            'h1,h2{line-height:1.2}h2{margin-top:1.7em}.scroll{max-width:100%;overflow:auto}'
            'table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;'
            'border:1px solid #c9d4dc;padding:.55em .75em}th{background:#edf2f5}'
            'td{overflow-wrap:anywhere}ul{padding-left:1.15em;margin:0}summary{cursor:pointer}'
            'a{color:#075993}code{overflow-wrap:anywhere}@media(max-width:650px){body{margin:1rem}table{min-width:48rem}}'
            '</style></head><body><main>' + "".join(sections) + '</main></body></html>')


def write_text(output, content):
    temporary = tempfile.NamedTemporaryFile(dir=output.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with temporary:
            temporary.write(content)
        os.replace(temporary.name, output)
    finally:
        Path(temporary.name).unlink(missing_ok=True)

def write_report(state):
    journal = json.loads(state.read_text(encoding="utf-8-sig"))
    output = state.with_suffix(".html")
    write_text(output, make_report(journal))
    print(output)


def material_hashes(lesson):
    return {
        item["path"]: item["sha256"] for item in lesson["files"]
        if Path(item["path"]).suffix.casefold() in {".pdf", ".doc", ".docx"}
    }


def pdf_hashes(lessons):
    hashes = {}
    for lesson in lessons:
        for item in lesson["files"]:
            if Path(item["path"]).suffix.casefold() == ".pdf":
                hashes[lesson["name"], item["path"]] = item["sha256"]
    return hashes


def inventory(source, state, module):
    source = source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError("Укажите каталог, непосредственно содержащий папки уроков.")
    previous = state.read_bytes() if state.exists() else None
    if previous is not None:
        journal = json.loads(previous.decode("utf-8-sig"))
        if journal.get("module") != module or journal.get("source") != str(source):
            raise ValueError("Этот журнал относится к другой папке или модулю.")
    else:
        journal = {"module": module, "source": str(source), "proposed_project": "", "confirmed_project": "",
                   "evidence": [], "lessons": [], "operations": []}
    lessons = sorted((p for p in source.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
    old = {lesson["name"]: lesson for lesson in journal["lessons"]}
    fresh = []
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for directory in lessons:
        lesson = inspect_lesson(directory)
        earlier = old.get(lesson["name"])
        if earlier:
            merged = dict(earlier)
            for key in ("folders", "files", "read_errors"):
                merged[key] = lesson[key]
            if material_hashes(earlier) != material_hashes(lesson):
                merged.update(test="", coverage="", comment="")
                journal["operations"].append({"time": now, "lesson": lesson["name"], "action": "Сверка описи",
                                              "result": "Изменились PDF или файлы Word. Требуется новая проверка материалов."})
            lesson = merged
        fresh.append(lesson)
    journal["lessons"] = fresh
    if previous is not None and pdf_hashes(old.values()) != pdf_hashes(fresh):
        journal["evidence"] = []
        journal["proposed_project"] = ""
        journal["operations"].append({"time": now, "lesson": "", "action": "Сверка PDF",
                                      "result": "Состав PDF изменился. Повторно посмотреть обложки и сверить выбранный проект."})
    journal["operations"].append({
        "time": now,
        "lesson": "", "action": "Опись переданного комплекта",
        "result": f"Папок уроков — {len(lessons)}. Файлов — {sum(len(row['files']) for row in journal['lessons'])}.",
    })
    state.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(journal, ensure_ascii=False, indent=2)
    if previous is None:
        with state.open("x", encoding="utf-8") as file:
            file.write(payload)
    else:
        if state.read_bytes() != previous:
            raise ValueError("Журнал был изменён во время чтения файлов. Повторите сверку описи.")
        write_text(state, payload)
    write_report(state)


def render_page(pdf, output, page):
    if pdf.suffix.lower() != ".pdf" or output.suffix.lower() != ".png" or page < 1:
        raise ValueError("Укажите входной PDF, выходной PNG и положительный номер страницы.")
    renderer = shutil.which("pdftoppm")
    if not renderer:
        raise ValueError("Для просмотра страниц нужен pdftoppm из Poppler или среды Codex.")
    with tempfile.TemporaryDirectory() as workspace, pdf.open("rb") as original:
        # stdin handles long Windows paths and filenames outside the renderer's code page.
        subprocess.run([renderer, "-f", str(page), "-l", str(page), "-singlefile", "-scale-to", "1400",
                        "-png", "-", "page"], stdin=original, cwd=workspace, check=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(workspace) / "page.png", output)
    print(output)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    cover = commands.add_parser("cover", help="Отрисовать страницу для визуального выбора проекта.")
    cover.add_argument("pdf", type=Path)
    cover.add_argument("output", type=Path)
    cover.add_argument("--page", type=int, default=1)
    inv = commands.add_parser("inventory", help="Составить опись реальных папок и файлов уроков.")
    inv.add_argument("source", type=Path)
    inv.add_argument("state", type=Path)
    inv.add_argument("--module", required=True)
    report = commands.add_parser("report", help="Обновить HTML из журнала.")
    report.add_argument("state", type=Path)
    args = cli.parse_args()
    if args.command == "cover":
        render_page(args.pdf, args.output, args.page)
        return
    if args.state.suffix.lower() != ".json":
        cli.error("Укажите путь к журналу с расширением .json.")
    if args.command == "inventory":
        inventory(args.source, args.state, args.module)
    else:
        write_report(args.state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
