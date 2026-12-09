const copyButton = document.querySelector("[data-copy]");
const copyStatus = document.querySelector("#copy-status");

if (copyButton && copyStatus) {
  const prompt = document.getElementById(copyButton.dataset.copy);
  if (prompt) {
    copyButton.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(prompt.textContent.trim());
        copyStatus.textContent = "Запрос скопирован.";
      } catch {
        const selection = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(prompt);
        selection.removeAllRanges();
        selection.addRange(range);
        copyStatus.textContent = "Запрос выделен. Скопируйте его с клавиатуры.";
      }
    });
  }
}

const viewer = document.querySelector("#style-viewer");
const samples = [...document.querySelectorAll(".style-sheet")];

if (viewer && typeof viewer.showModal === "function" && samples.length) {
  const title = viewer.querySelector("#viewer-title");
  const count = viewer.querySelector("#viewer-count");
  const image = viewer.querySelector(".viewer-image");
  const viewport = viewer.querySelector(".viewer-scroll");
  const closeButton = viewer.querySelector("[data-viewer-close]");
  const zoomButton = viewer.querySelector("[data-viewer-zoom]");
  let active = 0;
  let opener;
  let touchStart;

  function setZoom(zoomed) {
    viewport.classList.toggle("is-zoomed", zoomed);
    zoomButton.setAttribute("aria-pressed", String(zoomed));
    zoomButton.querySelector("[data-zoom-label]").textContent = zoomed ? "Уменьшить" : "Увеличить";
    viewport.scrollTo(0, 0);
  }

  function show(index) {
    active = (index + samples.length) % samples.length;
    const link = samples[active];
    const label = link.closest(".style-sample").querySelector("figcaption strong").textContent;
    title.textContent = label;
    count.textContent = `${active + 1} из ${samples.length}`;
    image.src = link.href;
    image.alt = `Страница главы «Пустой причал» с иллюстрацией. Оформление «${label}».`;
    viewport.scrollTo(0, 0);
  }

  for (const [index, link] of samples.entries()) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      opener = link;
      setZoom(false);
      show(index);
      viewer.showModal();
      closeButton.focus();
    });
  }

  for (const button of viewer.querySelectorAll("[data-viewer-step]")) {
    button.addEventListener("click", () => show(active + Number(button.dataset.viewerStep)));
  }

  zoomButton.addEventListener("click", () => setZoom(!viewport.classList.contains("is-zoomed")));
  closeButton.addEventListener("click", () => viewer.close());
  viewer.addEventListener("close", () => opener?.focus({ preventScroll: true }));
  viewer.addEventListener("click", event => {
    if (event.target === viewer) viewer.close();
  });
  viewer.addEventListener("keydown", event => {
    const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!direction || (event.target === viewport && viewport.classList.contains("is-zoomed"))) return;
    event.preventDefault();
    show(active + direction);
  });

  viewport.addEventListener("pointerdown", event => {
    if (event.pointerType === "touch" && event.isPrimary && !viewport.classList.contains("is-zoomed")) {
      touchStart = [event.clientX, event.clientY];
    }
  });
  viewport.addEventListener("pointercancel", () => { touchStart = undefined; });
  viewport.addEventListener("pointerup", event => {
    if (!touchStart || event.pointerType !== "touch" || !event.isPrimary) return;
    const x = event.clientX - touchStart[0];
    const y = event.clientY - touchStart[1];
    touchStart = undefined;
    if (Math.abs(x) > 48 && Math.abs(x) > 1.4 * Math.abs(y)) show(active + (x < 0 ? 1 : -1));
  });
}

const demo = document.querySelector(".demo-frame");

if (demo) {
  const tabs = [...demo.querySelectorAll("[data-demo]")];
  const sheet = demo.querySelector(".demo-sheet");
  const demoImage = sheet.querySelector("img");
  const title = demo.querySelector("[data-demo-title]");
  const description = demo.querySelector("[data-demo-description]");
  const link = demo.querySelector("[data-demo-link]");
  const icon = link.querySelector(".icon");
  const label = link.querySelector("span:last-child");
  const modes = {
    reading: {
      src: "assets/styles/illustrated.webp",
      width: 1120,
      height: 1590,
      alt: "Начало главы «Пустой причал» с иллюстрацией причала после отлива",
      href: "demo/reading.html#loc-1",
      title: "Пустой причал",
      description: "Откройте главу, переключите оформление и сравните кегль, поля и развороты.",
      label: "Открыть главу в HTML",
      glyph: "screen",
    },
    print: {
      src: "demo/print/pages/page-3.png",
      width: 686,
      height: 993,
      alt: "Третья страница печатного PDF с иллюстрацией причала после отлива",
      href: "demo/print/index.html#page-3",
      title: "Физическая страница 3 из 4",
      description: "Иллюстрированная полоса из готового PDF. В полном просмотре доступны формат, встроенные шрифты и SHA-256.",
      label: "Открыть печатный просмотр",
      glyph: "print",
    },
  };

  function showDemo(key) {
    const mode = modes[key];
    demo.dataset.mode = key;
    for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.demo === key));
    demoImage.width = mode.width;
    demoImage.height = mode.height;
    demoImage.alt = mode.alt;
    demoImage.src = mode.src;
    sheet.href = link.href = mode.href;
    sheet.setAttribute("aria-label", mode.label);
    title.textContent = mode.title;
    description.textContent = mode.description;
    label.textContent = mode.label;
    icon.className = `icon icon-${mode.glyph}`;
  }

  for (const tab of tabs) tab.addEventListener("click", () => showDemo(tab.dataset.demo));
}
