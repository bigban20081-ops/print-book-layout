#import "styles.typ": book-style, numbered-chapter
#import "front-matter.typ": front-matter

#let book-title = "Линия отлива"
#set document(title: book-title)
#show: book-style

#front-matter(book-title)

// Порядок задаётся подключениями, независимо от имён файлов.
// Разрыв перед каждой главой находится вне блока с фолио.
#pagebreak(to: "odd")
#numbered-chapter[
  #counter(page).update(1)
  #include "chapters/pier.typ"
]

#pagebreak(to: "odd")
#numbered-chapter[
  #include "chapters/notebook.typ"
]
