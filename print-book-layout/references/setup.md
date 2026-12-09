# Установка программ для сборки и проверки

Устанавливайте инструменты в окружении, где работает агент. Для существующего книжного проекта используйте его инструмент вёрстки. Для сборки с манифестом нужен Typst CLI 0.15 или новее. Poppler разбирает экспортированный PDF, а Tesseract OCR с данными `eng` распознаёт номера страниц в кривых и изображениях. Для команды сборки с отчётом нужен Python 3.10 или новее. Если типография требует PDF/X или специальный профиль печати, дополнительно нужен валидатор по её ТЗ. [Сборка по манифесту](build-manifest.md) · [Предпечатная проверка](preflight.md)

## macOS

Если установлен Homebrew, выполните:

```sh
brew install typst poppler tesseract
```

Если `python3 --version` показывает версию ниже 3.10 или команда отсутствует, установите Python через `brew install python`. [Python для Homebrew](https://formulae.brew.sh/formula/python)

Для преобразования Markdown при необходимости установите `brew install pandoc`. [Typst CLI](https://typst.app/open-source/) · [Poppler для Homebrew](https://formulae.brew.sh/formula/poppler) · [Tesseract для Homebrew](https://formulae.brew.sh/formula/tesseract) · [Установка Pandoc](https://pandoc.org/installing.html)

## Debian и Ubuntu

Скачайте архив Typst для своей архитектуры, например x86-64 или ARM64. Распакуйте его и поместите исполняемый файл `typst` в каталог из `PATH`. Для установки без системных прав подойдёт `~/.local/bin`, если он добавлен в `PATH`. [Официальные выпуски Typst](https://github.com/typst/typst/releases)

```sh
sudo apt update
sudo apt install poppler-utils tesseract-ocr tesseract-ocr-eng
```

Для команды с отчётом установите `sudo apt install python3` и проверьте версию. Если репозиторий дистрибутива содержит более раннюю версию, используйте установленный в окружении Python 3.10 или новее. [Выпуски Python](https://www.python.org/downloads/)

Для преобразования Markdown при необходимости установите `sudo apt install pandoc`. В других дистрибутивах ищите эти программы в менеджере пакетов. [Состав poppler-utils в Ubuntu](https://packages.ubuntu.com/jammy/all/poppler-utils/filelist) · [Установка Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) · [Установка Pandoc](https://pandoc.org/installing.html)

## Windows

Для установки Typst через WinGet откройте PowerShell:

```powershell
winget install --id Typst.Typst --exact
```

Для Poppler и Tesseract на Windows x64 можно использовать Conda. В активном окружении выполните `conda install conda-forge::poppler conda-forge::tesseract`. Запускайте проверку из этого же окружения. Если агент работает в Ubuntu через WSL, следуйте инструкции для Ubuntu внутри WSL. [Typst CLI](https://typst.app/open-source/) · [Poppler в conda-forge](https://anaconda.org/conda-forge/poppler) · [Tesseract в conda-forge](https://anaconda.org/conda-forge/tesseract) · [Установка WSL](https://learn.microsoft.com/en-us/windows/wsl/install)

Для команды с отчётом установите Python 3.10 или новее. Если доступен Python Launcher, проверяйте версию командой `py -3 --version` и запускайте сборку через `py -3`. В активном окружении Conda можно использовать `python`. [Python в Windows](https://docs.python.org/3/using/windows.html)

Для преобразования Markdown при необходимости установите `winget install --source winget --exact --id JohnMacFarlane.Pandoc`. [Установка Pandoc](https://pandoc.org/installing.html)

## Проверьте окружение

Из корня скачанного репозитория выполните:

```sh
typst --version
python3 --version
pdfinfo -v
pdffonts -v
pdfimages -v
pdftotext -v
pdftoppm -v
pdftohtml -v
tesseract --version
tesseract --list-langs
typst compile print-book-layout/assets/sample-book.typ demo-book.pdf
pdfinfo demo-book.pdf
```

В списке языков Tesseract должен быть `eng`. Если его нет, установите данные английского языка по инструкции Tesseract. На Windows с Python Launcher используйте `py -3 --version`. Минимальный пример должен собраться в PDF из четырёх страниц. Если команда не найдена, проверьте `PATH` или активное окружение, затем откройте новый терминал агента. Для преобразования Markdown убедитесь, что `pandoc --list-output-formats` показывает формат `typst`. Если этого формата нет, установите свежую версию Pandoc. [Многоглавая сборка с отчётом](typst.md) · [Языковые данные Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) · [Установка Pandoc](https://pandoc.org/installing.html)
