// Лицевая проба по умолчанию. Для развёртки возьмите размеры из ТЗ типографии.
#let spread = false
#let front-width = 145mm
#let back-width = 145mm
#let panel-height = 210mm
#let spine-width = 0mm
#let bleed-size = 0mm
#let panel-safe = 12mm
#let show-folds = false // Линии сгиба только для цифровой пробы.

#let cover-title = [Линия отлива]
#let front-content = [
  #text(size: 28pt, weight: "bold")[#cover-title]

  #v(5mm)
  #text(size: 12pt)[Проба оформления обложки]
]
#let back-content = none // Аннотация и место под штрихкод по ТЗ.
#let spine-content = none // Оформление и направление текста по ТЗ.

#assert(panel-safe >= 0pt and bleed-size >= 0pt, message: "Поле и вылет должны быть неотрицательными.")
#assert(panel-height > 2 * panel-safe and front-width > 2 * panel-safe, message: "Проверьте размеры лицевой стороны и безопасное поле.")
#if spread {
  assert(back-width > 2 * panel-safe and spine-width >= 0pt, message: "Проверьте размеры задней стороны и корешка.")
}
#let trim-width = if spread { back-width + spine-width + front-width } else { front-width }
#set document(title: cover-title)
#set text(font: "Libertinus Serif", lang: "ru", fill: rgb("#24342e"))
#set page(
  width: trim-width,
  height: panel-height,
  margin: 0pt,
  bleed: bleed-size,
  background: rect(width: 100%, height: 100%, fill: rgb("#e2eae2"), stroke: none),
)

#let panel(width, body) = block(
  width: width,
  height: panel-height,
  inset: panel-safe,
  spacing: 0pt,
  breakable: false,
  align(center + horizon, body),
)

#if spread {
  if show-folds {
    for boundary in (back-width, back-width + spine-width).dedup() {
      place(top + left, dx: boundary, line(length: panel-height, angle: 90deg, stroke: 0.35pt + gray))
    }
  }
  grid(
    columns: (back-width, spine-width, front-width),
    rows: (panel-height,),
    gutter: 0pt,
    panel(back-width, back-content),
    align(center + horizon, spine-content),
    panel(front-width, front-content),
  )
} else {
  panel(front-width, front-content)
}
