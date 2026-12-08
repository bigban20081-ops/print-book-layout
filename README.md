# Print Book Layout

Скилл для агентов, которые верстают печатные книги или проверяют готовый макет. Он подходит для прозы, иллюстрированных детских книг и изданий со сносками, таблицами или указателями. Скилл работает с существующим инструментом вёрстки. Для нового проекта есть многоглавый шаблон Typst и команда сборки с проверкой готового PDF.

## Установка

Скачайте или клонируйте репозиторий. Из его корня скопируйте папку скилла целиком в каталог навыков вашего агента. Для Codex можно установить её только в нужный проект или во все проекты. [Документация Codex](https://learn.chatgpt.com/docs/build-skills) · [Формат Agent Skills](https://agentskills.io/specification)

```sh
# Установка для всех проектов Codex
mkdir -p ~/.agents/skills
cp -R print-book-layout ~/.agents/skills/
```

Для установки в один проект поместите папку `print-book-layout` в его `.agents/skills/`. Для другого агента проверьте, где он ищет скиллы. Если автоматического обнаружения нет, передайте агенту путь к `print-book-layout/SKILL.md` и сохраните всю папку скилла, включая `scripts/`.

## Необходимые программы

- **Typst CLI** для сборки макета Typst и демонстрационного примера.
- **Poppler** для просмотра параметров и рендера итогового PDF. Пакет должен включать `pdfinfo`, `pdffonts`, `pdfimages` и `pdftoppm`.
- **Python 3.10+** для команды сборки с отчётом.
- **Pandoc** — по желанию, если нужно преобразовать Markdown в Typst.

Команды установки для macOS, Linux и Windows и проверка окружения описаны в [инструкции по установке программ](print-book-layout/references/setup.md).

## Первый запуск

Соберите пример из корня скачанного репозитория. Папка `book-demo-output` должна быть новой.

```sh
python3 print-book-layout/scripts/build-book.py print-book-layout/assets/typst-starter/book.typ --output-dir book-demo-output --trim-mm 145 210 --expected-pages 5 --font-prefix LibertinusSerif
```

На Windows с Python Launcher используйте `py -3` вместо `python3`. В выходной папке появятся `book.pdf`, рендеры страниц, `report.md` для просмотра и `report.json` для автоматизации. Подробности и параметры проверки описаны в [рецепте Typst](print-book-layout/references/typst.md).

Для работы с агентом можно использовать такой запрос:

> Используй $print-book-layout. Подготовь из этих глав и иллюстраций макет печатной книги. Сверь параметры с ТЗ типографии, собери пробные страницы и проверь итоговый PDF. В отчёте перечисли результаты и открытые вопросы.

- [Инструкция агента](print-book-layout/SKILL.md)
- [Редакторский чек-лист главы перед вёрсткой](print-book-layout/assets/chapter-editorial-checklist.md)
- [Шаблон производственного брифа](print-book-layout/assets/print-brief.md)
- [Развороты иллюстрированной книги](print-book-layout/references/illustrated-narrative.md)
- [Лист приёмки печатного макета](print-book-layout/assets/review-sheet.md)
- [Многоглавый шаблон Typst](print-book-layout/assets/typst-starter/book.typ)

## Визуальная концепция и иллюстрации

Скопируйте нужные шаблоны в проект. Порядок работы от пробного разворота до проверки выбранного файла в PDF описан в [процессе утверждения иллюстраций](print-book-layout/references/illustration-approval.md).

- [Визуальная концепция книги](print-book-layout/assets/visual-brief.md)
- [Карточка эталона персонажа](print-book-layout/assets/character-reference.md)
- [Реестр иллюстраций и версий](print-book-layout/assets/illustration-register.md)

## Размещение на GitHub

Используйте содержимое этой папки как корень отдельного репозитория. Достаточно опубликовать этот README и каталог `print-book-layout/`. Для открытой публикации укажите условия использования, выбранные владельцем материалов.
