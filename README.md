# Intly Print Book

Открытый скилл `print-book-layout` для агентов, которые верстают печатные книги или проверяют готовый макет. Он подходит для прозы, иллюстрированных детских книг и изданий со сносками, таблицами или указателями. Для нового проекта есть шаблоны блока и обложки, редакторские формы и команда сборки Typst с проверкой утверждённых входов и готового PDF.

[Сайт скилла и живой пример HTML](https://bigban20081-ops.github.io/print-book-layout/)

## Установка

### Попросите своего агента установить скилл

Скопируйте этот запрос в чат с агентом в нужном проекте.

```text
Установи скилл print-book-layout для этого проекта.
Скачай ZIP со страницы стабильного релиза.
https://github.com/bigban20081-ops/print-book-layout/releases/latest
Распакуй папку print-book-layout целиком в каталог скиллов проекта.
Для Codex это .agents/skills/ в корне проекта.
Проверь, что SKILL.md и остальные файлы на месте.

Проверь окружение по references/setup.md из установленного скилла.
Для сборки нужны Typst CLI 0.15+, утилиты Poppler и Tesseract OCR с языком eng.
Проверь версии доступных интерпретаторов Python и выбери Python 3.10+.
Если python3 старее, поищи другой установленный интерпретатор.

Выбранным Python запусти scripts/init-book.py из установленного скилла,
чтобы создать отдельный тестовый проект. Затем запусти scripts/build-book.py
с манифестом book.json из шаблона и новым выходным каталогом.
Проверь, что появился book.pdf и статус в report.json равен pass.

Затем запусти scripts/build-html.py дважды. Используй --manifest с book.json
для режима чтения и --pdf с собранным book.pdf для печатного просмотра.
Для каждого режима укажи новый --output-dir и проверь, что появился index.html.

Сообщи путь установки, версию Python, результат сборки и пути к PDF, отчёту и HTML.
Если для сборки не хватает зависимости, укажи её и команду из references/setup.md.
```

### Ручная установка

Скачайте ZIP со страницы [стабильного релиза](https://github.com/bigban20081-ops/print-book-layout/releases/latest) и распакуйте его. Скопируйте папку `print-book-layout` целиком в каталог навыков агента. Если используете Git, для воспроизводимой установки укажите тег выбранного релиза при клонировании. [Документация Codex](https://learn.chatgpt.com/docs/build-skills) · [Формат Agent Skills](https://agentskills.io/specification)

```sh
# Установка для всех проектов Codex
mkdir -p ~/.agents/skills
cp -R print-book-layout ~/.agents/skills/
```

Для установки в один проект поместите папку `print-book-layout` в его `.agents/skills/`. Для другого агента проверьте, где он ищет скиллы. Если автоматического обнаружения нет, передайте агенту путь к `print-book-layout/SKILL.md` и сохраните всю папку скилла, включая `scripts/`.

## Необходимые программы

- **Typst CLI 0.15+** для сборки с манифестом и демонстрационного примера.
- **Poppler** для проверки параметров, текста и рендера итогового PDF. Пакет должен включать `pdfinfo`, `pdffonts`, `pdfimages`, `pdftotext` и `pdftoppm`. Для сверки оглавления нужен `pdftohtml`.
- **Tesseract OCR** с данными `eng` для распознавания номеров страниц в кривых и изображениях.
- **Python 3.10+** для команды сборки с отчётом.
- **Pandoc** — по желанию, если нужно преобразовать Markdown в Typst.

Команды установки для macOS, Linux и Windows и проверка окружения описаны в [инструкции по установке программ](print-book-layout/references/setup.md).

Для реального тиража заполните [производственный бриф](print-book-layout/assets/print-brief.md) по [ТЗ выбранной типографии](print-book-layout/references/printer-requirements.md). В справочнике есть примеры требований российских типографий и платформ печати по запросу.

Перенесите согласованную геометрию в [`trim_mm` и `print_spec` манифеста](print-book-layout/references/build-manifest.md#как-подключить-геометрию-из-тз-типографии). Несовпадение обрезного формата, габаритов PDF или любого вылета блокирует приёмку даже при верном SHA-256.

Через [`chapter_text`](print-book-layout/references/build-manifest.md#как-сверить-утверждённый-текст-с-pdf) подключите утверждённые тексты глав. Сборка найдёт пропущенные при вёрстке блоки в итоговом PDF. Многоглавый шаблон уже содержит эталоны для пробной сборки.

[Производственные проверки](print-book-layout/references/production-checks.md) подключают безопасные поля по ТЗ, оглавление и связь обложки с блоком. Обзор разворотов `spreads.html` открывается из отчёта, а `--compare-pdf` добавляет сопоставление с предыдущим PDF.

## Первый запуск

Из корня скачанного репозитория создайте первый проект и соберите пример по манифесту.

```sh
python3 print-book-layout/scripts/init-book.py my-book
python3 print-book-layout/scripts/build-book.py --manifest my-book/book.json --output-dir my-book/build/proof
```

На Windows с Python Launcher используйте `py -3` вместо `python3`. В выходной папке появятся `book.pdf`, рендеры страниц, `report.md` и `report.json`. Полосы без содержимого или с одним номером страницы в колонтитуле блокируют приёмку. Отчёт указывает их физические номера. Чтобы собрать свой макет, обновите [список входов и настроек](print-book-layout/references/build-manifest.md) после согласования файлов. Для пробы обложки используйте `my-book/cover.json` и отдельный выходной каталог.

Для работы с агентом можно использовать такой запрос:

> Используй $print-book-layout. Подготовь из этих глав и иллюстраций макет печатной книги. Сверь параметры с ТЗ типографии, собери пробные страницы и проверь итоговый PDF. В отчёте перечисли результаты и открытые вопросы.

- [Инструкция агента](print-book-layout/SKILL.md)
- [Редакторский чек-лист главы перед вёрсткой](print-book-layout/assets/chapter-editorial-checklist.md)
- [Лист фактчекинга](print-book-layout/assets/fact-check.md)
- [Хьюменайзер для русскоязычной рукописи](print-book-layout/references/humanizing-ru.md)
- [Шаблон производственного брифа](print-book-layout/assets/print-brief.md)
- [Развороты иллюстрированной книги](print-book-layout/references/illustrated-narrative.md)
- [Лист приёмки печатного макета](print-book-layout/assets/review-sheet.md)
- [Лист визуальной приёмки конкретного PDF](print-book-layout/assets/pdf-acceptance.md)
- [Многоглавый шаблон Typst](print-book-layout/assets/typst-starter/book.typ)

## HTML-просмотр

После пробной сборки можно открыть обычный HTML для чтения или постраничный просмотр готового PDF:

```sh
python3 print-book-layout/scripts/build-html.py --manifest my-book/book.json --output-dir my-book/build/reading
python3 print-book-layout/scripts/build-html.py --pdf my-book/build/proof/book.pdf --output-dir my-book/build/preview
```

Откройте `index.html` из нужного каталога. В режиме чтения доступны пять книжных оформлений, кликабельное оглавление и переключатель «Страница / Разворот». На узком экране обе страницы разворота уменьшаются вместе. Рисунок с подписью переносится вместе с соседним текстом. [Инструкция по HTML-просмотру](print-book-layout/references/html-preview.md)

В обоих просмотрах есть раздел «Параметры макета». В режиме чтения он показывает гарнитуры, кегль, поля и количество листов HTML. В печатном просмотре доступны размеры страниц, данные о шрифтах и SHA-256 исходного PDF.

## Визуальная концепция и иллюстрации

Скопируйте нужные шаблоны в проект. Порядок работы от пробного разворота до проверки выбранного файла в PDF описан в [процессе утверждения иллюстраций](print-book-layout/references/illustration-approval.md).

- [Визуальная концепция книги](print-book-layout/assets/visual-brief.md)
- [Карточка эталона персонажа](print-book-layout/assets/character-reference.md)
- [Реестр иллюстраций и версий](print-book-layout/assets/illustration-register.md)

## Лицензия

Скилл распространяется по [лицензии MIT](LICENSE). Копия лицензии входит в каталог `print-book-layout/`, чтобы её можно было сохранить при установке скилла отдельно от репозитория.
