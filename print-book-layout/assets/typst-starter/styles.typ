#let book-style(body) = {
  set page(
    width: 145mm,
    height: 210mm,
    binding: left,
    margin: (inside: 23mm, outside: 16mm, top: 20mm, bottom: 23mm),
  )
  set text(font: "Libertinus Serif", lang: "ru", size: 12pt)
  set par(leading: 0.65em, spacing: 0.85em)

  show heading.where(level: 1): set align(center)
  show heading.where(level: 1): set block(below: 1.25em)

  body
}

#let numbered-chapter(body) = {
  set page(numbering: "1", number-align: center + bottom)
  body
}
