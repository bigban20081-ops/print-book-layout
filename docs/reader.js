(() => {
  const reader = document.querySelector("#reader");
  const find = selector => reader.querySelector(selector);
  const windowEl = find(".reader-window");
  const paper = find(".paper");
  const prev = find("[data-prev]");
  const next = find("[data-next]");
  const zoom = find("[data-zoom]");
  const close = find("[data-close]");
  const wide = matchMedia("(min-width: 720px)");
  const pageCount = 5;
  let opener, book, page, touch;

  function setZoom(value) {
    zoom.setAttribute("aria-pressed", String(value));
    zoom.setAttribute("aria-label", value ? "Уменьшить" : "Увеличить");
    windowEl.classList.toggle("zoom", value);
    windowEl.scrollTo(0, 0);
  }

  function render() {
    setZoom(false);
    // The cover stands alone. Interior page 1 begins the first spread.
    if (wide.matches && page > 0 && page % 2 === 0) page--;
    const spread = page > 0 && wide.matches && page + 1 < pageCount;
    paper.classList.toggle("spread", spread);
    paper.replaceChildren();
    for (let i = page; i <= page + Number(spread); i++) {
      const image = new Image();
      image.alt = i ? "Страница " + i : "Обложка";
      image.draggable = false;
      image.src = "books/" + book + "/" + (i + 1) + ".webp";
      paper.append(image);
    }
    find(".position").textContent = page === 0 ? "Обложка" :
      (spread ? page + "–" + (page + 1) : page) + " из " + (pageCount - 1);
    prev.disabled = page === 0;
    next.disabled = page + paper.childElementCount >= pageCount;
  }

  function move(by) {
    if (by < 0 ? prev.disabled : next.disabled) return;
    page += by > 0 ? paper.childElementCount : -1;
    render();
  }
  function open(link, source) {
    if (!reader.showModal) return location.assign(link.href);
    opener = source;
    page = 0;
    book = link.dataset.book;
    find("#reader-title").textContent = link.querySelector("h3").textContent;
    find("[data-pdf]").href = link.href;
    render();
    reader.showModal();
    close.focus({preventScroll:true});
  }
  for (const link of document.querySelectorAll("a[data-book]")) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      event.preventDefault();
      open(link, link);
    });
    const button = link.closest(".volume").querySelector("[data-read]");
    button.addEventListener("click", () => open(link, button));
  }
  find(".like-this").addEventListener("click", () => {
    const kind = document.querySelector("#kind");
    kind.selectedIndex = ["fox", "letters", "garden"].indexOf(book);
    kind.dispatchEvent(new Event("change"));
    opener = null;
    reader.close();
    kind.focus({preventScroll:true});
  });
  wide.addEventListener("change", () => { if (reader.open) render(); });
  reader.addEventListener("close", () => opener?.focus({preventScroll:true}));
  reader.addEventListener("click", event => { if (event.target === reader) reader.close(); });
  close.addEventListener("click", () => reader.close());
  zoom.addEventListener("click", () => setZoom(!windowEl.classList.contains("zoom")));
  prev.addEventListener("click", () => move(-1));
  next.addEventListener("click", () => move(1));
  reader.addEventListener("keydown", event => {
    if (event.target === windowEl && windowEl.classList.contains("zoom")) return;
    if (["ArrowLeft","ArrowRight"].includes(event.key)) {
      event.preventDefault();
      move(event.key === "ArrowLeft" ? -1 : 1);
    }
  });
  windowEl.addEventListener("touchstart", event => {
    touch = event.touches.length === 1 && !windowEl.classList.contains("zoom") ? event.touches[0] : null;
  }, {passive:true});
  windowEl.addEventListener("touchcancel", () => { touch = null; });
  windowEl.addEventListener("touchend", event => {
    if (!touch) return;
    const x = event.changedTouches[0].clientX - touch.clientX;
    const y = event.changedTouches[0].clientY - touch.clientY;
    touch = null;
    if (Math.abs(x) > Math.max(45, 1.5 * Math.abs(y))) move(x < 0 ? 1 : -1);
  });
})();
