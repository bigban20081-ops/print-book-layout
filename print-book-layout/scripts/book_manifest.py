"""Read a book manifest and verify the exact inputs used for publication."""

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath


DEFAULT_GEOMETRY_TOLERANCE_MM = 0.1


class ManifestError(ValueError):
    """The manifest or the inputs for the approved build do not match."""


@dataclass(frozen=True)
class PrintSpec:
    source: str
    media_mm: tuple[float, float]
    tolerance_mm: float
    bleed_mm: dict[str, float]
    binding: str | None
    safe_mm: dict[str, float] = field(default_factory=dict)

    def _physical_sides(self, sides: dict[str, float], page: int) -> dict[str, float]:
        if "left" in sides:
            left, right = sides["left"], sides["right"]
        else:
            inside_left = (self.binding == "left") == (page % 2 == 1)
            left, right = (sides["inside"], sides["outside"]) if inside_left else (sides["outside"], sides["inside"])
        return {"top": sides["top"], "right": right, "bottom": sides["bottom"], "left": left}

    def physical_bleed_mm(self, page: int) -> dict[str, float]:
        return self._physical_sides(self.bleed_mm, page)

    def physical_safe_mm(self, page: int) -> dict[str, float]:
        return self._physical_sides(self.safe_mm, page)


@dataclass(frozen=True)
class TocSpec:
    pages: tuple[int, ...]
    entries: dict[str, str]
    links: str


@dataclass(frozen=True)
class CoverSpec:
    pdf_sha256: str
    page_count: int
    paper: str
    template: str
    back_mm: float
    spine_mm: float
    front_mm: float
    height_mm: float


@dataclass(frozen=True)
class BookManifest:
    root: Path
    entry: Path
    trim_mm: tuple[float, float]
    expected_pages: int | None
    font_prefixes: tuple[str, ...]
    min_ppi: int | None
    chapters: tuple[str, ...]
    files: dict[str, dict[str, str]]
    reviews: tuple[dict[str, str], ...]
    print_spec: PrintSpec | None = None
    chapter_text: dict[str, str] = field(default_factory=dict)
    toc: TocSpec | None = None
    paper: str | None = None
    cover_for: CoverSpec | None = None


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ManifestError(f"Повторяющийся ключ JSON: {key!r}.")
        value[key] = item
    return value


def _invalid_json_constant(token):
    raise ManifestError(f"Недопустимое значение JSON: {token}.")


def _read_json(path):
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_invalid_json_constant,
        )
    except (OSError, ValueError) as error:
        raise ManifestError(f"Не удалось прочитать {path}: {error}") from error


def _object(value, required, optional, label):
    if not isinstance(value, dict):
        raise ManifestError(f"{label}: ожидается объект JSON.")
    missing = required - value.keys()
    extra = value.keys() - required - optional
    if missing:
        raise ManifestError(f"{label}: отсутствуют поля {', '.join(sorted(missing))}.")
    if extra:
        raise ManifestError(f"{label}: неизвестные поля {', '.join(sorted(extra))}.")
    return value


def _array(value, label):
    if not isinstance(value, list):
        raise ManifestError(f"{label}: ожидается массив JSON.")
    return value


def _nonblank(value, label):
    if not isinstance(value, str) or not value.strip() or re.search(r"[\ud800-\udfff]", value):
        raise ManifestError(f"{label}: ожидается непустая строка Unicode.")
    return value


def _optional_positive_int(data, key):
    if key not in data:
        return None
    value = data[key]
    if type(value) is not int or value < 1:
        raise ManifestError(f"{key}: ожидается положительное целое число.")
    return value


def _millimeters(value, label, *, allow_zero=False):
    minimum = "неотрицательное" if allow_zero else "положительное"
    error = f"{label}: ожидается конечное {minimum} число в мм."
    if type(value) not in (int, float):
        raise ManifestError(error)
    try:
        number = float(value)
    except OverflowError:
        raise ManifestError(error) from None
    if not math.isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        raise ManifestError(error)
    return number


def _dimensions_mm(value, label):
    if len(_array(value, label)) != 2:
        raise ManifestError(f"{label}: укажи ширину и высоту в мм.")
    width, height = value
    return _millimeters(width, f"{label}[0]"), _millimeters(height, f"{label}[1]")


def _side_dimensions(value, label, binding):
    logical = isinstance(value, dict) and ("inside" in value or "outside" in value)
    horizontal = ("inside", "outside") if logical else ("left", "right")
    sides = _object(value, {"top", "bottom", *horizontal}, set(), label)
    if logical and binding is None:
        raise ManifestError(f"{label}: для inside и outside укажи print_spec.binding.")
    return {key: _millimeters(amount, f"{label}.{key}", allow_zero=True) for key, amount in sides.items()}, horizontal


def _parse_print_spec(value, trim_mm):
    label = "print_spec"
    data = _object(value, {"source", "bleed_mm"}, {"media_mm", "tolerance_mm", "binding", "safe_mm"}, label)
    source = _nonblank(data["source"], f"{label}.source")
    binding = data.get("binding")
    if "binding" in data and binding not in ("left", "right"):
        raise ManifestError(f"{label}.binding: укажи left или right для внутреннего края первой физической страницы.")
    bleed, horizontal = _side_dimensions(data["bleed_mm"], f"{label}.bleed_mm", binding)
    safe = {}
    if "safe_mm" in data:
        safe, across = _side_dimensions(data["safe_mm"], f"{label}.safe_mm", binding)
        if sum(safe[side] for side in across) >= trim_mm[0] or safe["top"] + safe["bottom"] >= trim_mm[1]:
            raise ManifestError(f"{label}.safe_mm: поля должны оставлять положительную безопасную зону.")

    if "media_mm" in data:
        media = _dimensions_mm(data["media_mm"], f"{label}.media_mm")
    else:
        media = _dimensions_mm([
            trim_mm[0] + bleed[horizontal[0]] + bleed[horizontal[1]],
            trim_mm[1] + bleed["top"] + bleed["bottom"],
        ], f"{label}.media_mm (расчёт)")
    tolerance = _millimeters(data.get("tolerance_mm", DEFAULT_GEOMETRY_TOLERANCE_MM), f"{label}.tolerance_mm")
    return PrintSpec(source, media, tolerance, bleed, binding, safe)


def _parse_toc(value, chapters):
    data = _object(value, {"pages", "entries"}, {"links"}, "toc")
    pages = _array(data["pages"], "toc.pages")
    if not pages or any(type(page) is not int or page < 1 for page in pages) or sorted(set(pages)) != pages:
        raise ManifestError("toc.pages: укажи физические страницы оглавления по возрастанию без повторов.")
    entries = _object(data["entries"], set(chapters), set(), "toc.entries")
    if not chapters:
        raise ManifestError("toc: в манифесте нет глав для сверки оглавления.")
    titles = {chapter: _nonblank(entries[chapter], f"toc.entries[{chapter}]") for chapter in chapters}
    links = data.get("links", "if_present")
    if links not in ("if_present", "required"):
        raise ManifestError("toc.links: укажи if_present или required.")
    return TocSpec(tuple(pages), titles, links)


def _parse_cover(value):
    dimensions = ("back_mm", "spine_mm", "front_mm", "height_mm")
    data = _object(value, {"pdf_sha256", "page_count", "paper", "template", *dimensions}, set(), "cover_for")
    digest = _nonblank(data["pdf_sha256"], "cover_for.pdf_sha256")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise ManifestError("cover_for.pdf_sha256: укажи 64 шестнадцатеричных знака SHA-256 блока.")
    pages = _optional_positive_int(data, "page_count")
    paper = _nonblank(data["paper"], "cover_for.paper")
    template = _nonblank(data["template"], "cover_for.template")
    sizes = {name: _millimeters(data[name], f"cover_for.{name}", allow_zero=name == "spine_mm")
             for name in dimensions}
    return CoverSpec(digest.lower(), pages, paper, template, **sizes)


def _relative_path(value, label):
    value = _nonblank(value, label)
    if value.startswith("/") or re.search(r"[\\:\x00-\x1f]", value) or ".." in value.split("/"):
        raise ManifestError(f"{label}: нужен относительный POSIX-путь без «..»: {value!r}.")
    relative = PurePosixPath(value)
    if not relative.parts:
        raise ManifestError(f"{label}: укажи путь к файлу.")
    return relative.as_posix()


def _typst_path(value, label):
    path = _relative_path(value, label)
    if PurePosixPath(path).suffix.lower() != ".typ":
        raise ManifestError(f"{label}: ожидается файл Typst (.typ): {path}.")
    return path


def _project_file(root, relative):
    path = root
    for part in PurePosixPath(relative).parts:
        path /= part
        if path.is_symlink():
            raise ManifestError(f"Символическая ссылка в пути к файлу проекта: {relative}.")
    if not path.is_file():
        raise ManifestError(f"В проекте отсутствует файл: {relative}.")
    return path


def _parse_files(data):
    files = {}
    for index, row in enumerate(_array(data, "files"), start=1):
        label = f"files[{index}]"
        row = _object(row, {"path", "version", "sha256"}, set(), label)
        path = _relative_path(row["path"], f"{label}.path")
        if path in files:
            raise ManifestError(f"Повторяющийся путь в files: {path}.")
        version = _nonblank(row["version"], f"{label}.version")
        sha256 = _nonblank(row["sha256"], f"{label}.sha256")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", sha256):
            raise ManifestError(f"{label}.sha256: ожидалось 64 шестнадцатеричных знака для {path}.")
        files[path] = {"version": version, "sha256": sha256.lower()}
    return files


def _parse_chapter_text(value, chapters, files):
    if not isinstance(value, dict):
        raise ManifestError("chapter_text: ожидается объект с путями к главам и текстовым эталонам.")
    if set(value) != set(chapters):
        raise ManifestError("chapter_text: укажи ровно один эталон для каждой главы из chapters.")

    references = {}
    for chapter in chapters:
        label = f"chapter_text[{chapter}]"
        path = _relative_path(value[chapter], label)
        if PurePosixPath(path).suffix.lower() != ".txt":
            raise ManifestError(f"{label}: нужен текстовый файл .txt в UTF-8.")
        if path not in files:
            raise ManifestError(f"{label}: добавь утверждённые версию и SHA-256 для {path} в files.")
        if path in references.values():
            raise ManifestError(f"{label}: один и тот же эталон нельзя использовать для нескольких глав: {path}.")
        references[chapter] = path
    return references


def read_approved_chapter_text(manifest: BookManifest, chapter: str) -> str:
    """Read and verify the exact bytes that will be used for the PDF comparison."""
    relative = manifest.chapter_text[chapter]
    try:
        data = _project_file(manifest.root, relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest.files[relative]["sha256"]:
            raise ManifestError(f"Эталон изменился после проверки SHA-256: {relative}.")
        return data.decode("utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise ManifestError(f"Не удалось прочитать эталон {relative} в UTF-8: {error}") from error


def _parse_reviews(data, root):
    reviews = []
    names = set()
    for index, row in enumerate(_array(data, "reviews"), start=1):
        label = f"reviews[{index}]"
        row = _object(row, {"name", "status"}, {"scope", "path", "note"}, label)
        name = _nonblank(row["name"], f"{label}.name")
        if name in names:
            raise ManifestError(f"Повторяющееся название проверки: {name!r}.")
        names.add(name)
        status = row["status"]
        if status not in ("pass", "pending", "not_applicable"):
            raise ManifestError(f"{label}.status: укажи pass, pending или not_applicable.")
        review = {"name": name, "status": status}
        if "scope" in row:
            scope = row["scope"]
            if scope not in ("inputs", "pdf"):
                raise ManifestError(f"{label}.scope: укажи inputs или pdf.")
            review["scope"] = scope
        elif status == "pass":
            raise ManifestError(
                f"{label}.scope: для pass укажи inputs для проверки исходников "
                "или pdf для приёмки конкретного PDF."
            )
        if "path" in row:
            path = _relative_path(row["path"], f"{label}.path")
            if (review.get("scope"), status) != ("pdf", "pass"):
                _project_file(root, path)
            review["path"] = path
        elif status == "pass":
            raise ManifestError(f"{label}.path: укажи документ, подтверждающий принятую проверку.")
        if "note" in row:
            if not isinstance(row["note"], str) or re.search(r"[\ud800-\udfff]", row["note"]):
                raise ManifestError(f"{label}.note: ожидается строка Unicode.")
            review["note"] = row["note"]
        reviews.append(review)
    return tuple(reviews)


def read_review_pdf_sha256(root: Path, relative: str) -> str:
    """Read the one PDF digest declared by a manual review's evidence file."""
    try:
        path = _project_file(root, relative)
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise ManifestError(f"{relative}: не удалось прочитать лист приёмки в UTF-8: {error}") from error

    declarations = [line.strip() for line in lines if re.match(r"^\s*PDF-SHA-256\b", line)]
    if len(declarations) != 1:
        raise ManifestError(f"{relative}: нужна ровно одна отдельная строка PDF-SHA-256 = <64 hex>.")
    match = re.fullmatch(r"PDF-SHA-256[ \t]*=[ \t]*([a-fA-F0-9]{64})", declarations[0])
    if not match:
        raise ManifestError(f"{relative}: укажи 64 шестнадцатеричных знака после PDF-SHA-256 =.")
    return match[1].lower()


def load_manifest(path: Path) -> BookManifest:
    """Parse a manifest relative to its directory and validate its declarations."""
    try:
        if path.is_symlink():
            raise ManifestError(f"Путь к манифесту должен указывать на файл: {path}.")
        path = path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ManifestError(f"Не удалось открыть манифест {path}: {error}") from error

    required = {"version", "entry", "trim_mm", "chapters", "files"}
    optional = {"expected_pages", "font_prefixes", "min_ppi", "reviews", "print_spec", "chapter_text",
                "toc", "paper", "cover_for"}
    data = _object(_read_json(path), required, optional, "Манифест")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ManifestError("version: поддерживается версия манифеста 1.")

    trim_mm = _dimensions_mm(data["trim_mm"], "trim_mm")
    print_spec = _parse_print_spec(data["print_spec"], trim_mm) if "print_spec" in data else None

    font_prefixes = tuple(
        _nonblank(item, "font_prefixes")
        for item in _array(data.get("font_prefixes", []), "font_prefixes")
    )
    if any(any(char.isspace() for char in item) for item in font_prefixes):
        raise ManifestError("font_prefixes: ожидаются непустые имена шрифтов без пробелов.")
    if len(font_prefixes) != len(set(font_prefixes)):
        raise ManifestError("font_prefixes: повторяющиеся имена шрифтов.")

    entry = _typst_path(data["entry"], "entry")
    chapters = tuple(_typst_path(item, "chapters") for item in _array(data["chapters"], "chapters"))
    if len(chapters) != len(set(chapters)):
        raise ManifestError("chapters: повторяющиеся пути к главам.")
    if entry in chapters:
        raise ManifestError("chapters: основной файл entry не может быть главой.")
    cover_for = _parse_cover(data["cover_for"]) if "cover_for" in data else None
    if cover_for is not None and (chapters or print_spec is None):
        raise ManifestError("cover_for: нужен отдельный манифест обложки с print_spec и пустым chapters.")
    files = _parse_files(data["files"])
    undeclared = [source for source in (entry, *chapters) if source not in files]
    if undeclared:
        raise ManifestError(f"В files отсутствуют утверждённые записи: {', '.join(undeclared)}.")

    return BookManifest(
        root=path.parent,
        entry=path.parent / entry,
        trim_mm=trim_mm,
        expected_pages=_optional_positive_int(data, "expected_pages"),
        font_prefixes=font_prefixes,
        min_ppi=_optional_positive_int(data, "min_ppi"),
        chapters=chapters,
        files=files,
        reviews=_parse_reviews(data.get("reviews", []), path.parent),
        print_spec=print_spec,
        chapter_text=_parse_chapter_text(data["chapter_text"], chapters, files) if "chapter_text" in data else {},
        toc=_parse_toc(data["toc"], chapters) if "toc" in data else None,
        paper=_nonblank(data["paper"], "paper") if "paper" in data else None,
        cover_for=cover_for,
    )


def verify_files(manifest: BookManifest) -> dict:
    """Verify every declared project file against its approved SHA-256."""
    errors = []
    checked = []
    for relative, approved in manifest.files.items():
        try:
            path = _project_file(manifest.root, relative)
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
        except (OSError, ManifestError) as error:
            errors.append(f"{relative}: {error}")
            continue
        actual = digest.hexdigest()
        if actual != approved["sha256"]:
            errors.append(
                f"{relative} (версия {approved['version']}): "
                f"ожидался SHA-256 {approved['sha256']}, получен {actual}."
            )
        else:
            checked.append({"path": relative, **approved})
    if errors:
        raise ManifestError("\n".join(errors))
    return {"count": len(checked), "files": checked}


def verify_dependencies(manifest: BookManifest, deps_path: Path, cwd: Path) -> dict:
    """Require the Typst dependency list to match the manifest file list."""
    data = _read_json(deps_path)
    if not isinstance(data, dict):
        raise ManifestError("Отчёт Typst о зависимостях должен быть объектом JSON.")
    inputs = _array(data.get("inputs"), "Зависимости Typst: inputs")
    actual = set()
    for value in inputs:
        raw = _nonblank(value, "Зависимости Typst: путь")
        candidate = cwd / raw
        absolute = Path(os.path.abspath(candidate))
        try:
            relative = absolute.relative_to(manifest.root).as_posix()
        except ValueError as error:
            raise ManifestError(f"Зависимость Typst находится за пределами проекта: {raw}.") from error
        try:
            if candidate.resolve(strict=True) != _project_file(manifest.root, relative):
                raise ManifestError(f"Неоднозначный путь зависимости Typst: {raw}.")
        except (OSError, RuntimeError) as error:
            raise ManifestError(f"Не удалось проверить зависимость Typst {raw!r}: {error}") from error
        actual.add(relative)

    typst_inputs = manifest.files.keys() - manifest.chapter_text.values()
    extra = sorted(actual - typst_inputs)
    missing = sorted(typst_inputs - actual)
    if extra or missing:
        lines = []
        if extra:
            lines.append(f"Незарегистрированные зависимости Typst: {', '.join(extra)}.")
        if missing:
            lines.append(f"Утверждённые файлы не использованы при сборке: {', '.join(missing)}.")
        raise ManifestError("\n".join(lines))
    return {"count": len(actual), "files": sorted(actual)}


def verify_chapters(manifest: BookManifest, observed: object) -> dict:
    """Compare the rendered chapter markers with the declared order."""
    expected = list(manifest.chapters)
    actual = _array(observed, "Метки глав Typst")
    if any(not isinstance(chapter, str) for chapter in actual):
        raise ManifestError("Метки глав Typst должны содержать строки с путями к главам.")
    if actual != expected:
        raise ManifestError(f"Порядок глав отличается. Ожидалось {expected!r}, получено {actual!r}.")
    return {"expected": expected, "actual": actual}
