const viewer = document.querySelector("#style-viewer");
const styles = [...document.querySelectorAll(".style-sheet")];
const proofs = [...document.querySelectorAll("[data-proof]")];
const proofLink = document.querySelector(".proof a");

function selectProof(button) {
  const image = proofLink.querySelector("img");
  proofLink.href = image.src = "assets/proofs/" + button.dataset.proof + ".webp";
  document.querySelector(".proof-description").textContent = button.textContent + ". " + button.dataset.detail;
  image.alt = "Пример макета «" + button.textContent + "»";
  for (const choice of proofs) choice.setAttribute("aria-pressed", String(choice === button));
}

for (const button of proofs) button.addEventListener("click", () => selectProof(button));
for (const style of styles) {
  const zoom = document.createElement("span");
  zoom.className = "icon icon-zoom";
  zoom.setAttribute("aria-hidden", "true");
  style.append(zoom);
}

if (viewer && typeof viewer.showModal === "function" && styles.length) {
  const title = viewer.querySelector("#viewer-title");
  const count = viewer.querySelector("#viewer-count");
  const image = viewer.querySelector(".viewer-image");
  const viewport = viewer.querySelector(".viewer-scroll");
  const closeButton = viewer.querySelector("[data-viewer-close]");
  const zoomButton = viewer.querySelector("[data-viewer-zoom]");
  let samples = styles;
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
    const printing = samples === proofs;
    if (printing) selectProof(link);
    const label = printing ? link.textContent : link.closest(".style-sample").querySelector("figcaption strong").textContent;
    title.textContent = label;
    count.textContent = `${active + 1} из ${samples.length}`;
    image.src = printing ? proofLink.href : link.href;
    image.alt = printing ? proofLink.querySelector("img").alt : `Страница главы «Пустой причал» с иллюстрацией. Оформление «${label}».`;
    viewport.scrollTo(0, 0);
  }

  for (const link of [...styles, proofLink]) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      opener = link;
      setZoom(false);
      samples = link === proofLink ? proofs : styles;
      show(link === proofLink ? proofs.findIndex(item => item.getAttribute("aria-pressed") === "true") : styles.indexOf(link));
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

const menu = document.querySelector(".menu-toggle");
const masthead = document.querySelector(".masthead");
menu.hidden = false;

function closeMenu() {
  menu.setAttribute("aria-expanded", "false");
}
menu.addEventListener("click", () => {
  menu.setAttribute("aria-expanded", String(menu.getAttribute("aria-expanded") !== "true"));
});
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) closeMenu();
});
masthead.addEventListener("focusout", event => {
  if (!masthead.contains(event.relatedTarget)) closeMenu();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
    closeMenu();
    menu.focus();
  }
});

// Set data-store only to the published product page. All payment and delivery stay off-site.
const store = document.querySelector("[data-store]");
if (store?.dataset.store?.startsWith("https://")) {
  const product = document.createElement("a");
  product.href = store.dataset.store;
  product.className = "button dark";
  product.textContent = "Открыть страницу покупки";
  store.replaceWith(product);
}

const kind = document.querySelector("#kind");
const idea = document.querySelector("#idea");
const promptText = document.querySelector("#install-prompt");
const statusLine = document.querySelector("#copy-status");
const starts = [
  ["О девочке, которая научилась понимать язык птиц", "Уточни возраст ребёнка. Предложи героя и одну историю для чтения вслух. Сохрани внешность героев на всех рисунках."],
  ["О двух друзьях, открывших старый кинотеатр", "Обсуди со мной место действия и героев. Предложи конфликт, развязку и первую сцену. Проверь логику событий и звучание диалогов."],
  ["Как испечь первый хлеб дома", "Уточни, что читатель уже умеет. Разбей материал на короткие уроки с примерами и проверь факты по первоисточникам."],
  ["Воспоминания о летних каникулах у бабушки", "Предложи несколько вопросов для интервью. Используй только подтверждённые мной имена, даты и события. Спроси разрешение на использование семейных фотографий."],
  ["Какие главы и иллюстрации есть в моей рукописи", "Сначала спроси, где лежит копия рукописи. Сохрани оригинал и порядок глав. Не меняй текст без моего разрешения. Сверь текст в PDF с утверждённым оригиналом."],
];

function compose() {
  const [example, direction] = starts[kind.selectedIndex];
  idea.placeholder = "Например, " + example[0].toLowerCase() + example.slice(1);
  promptText.textContent = `Помоги мне создать ${kind.value.toLowerCase()}. ${idea.value.trim() ? "Вот моя задумка — " + idea.value.trim() : "Спроси меня о теме книги."}
${direction}

Работай в новой папке проекта, не перезаписывай мои файлы. Объясняй всё простыми словами. Установи Intly Print Book из стабильного архива https://github.com/bigban20081-ops/print-book-layout/releases/download/v1.2.1/print-book-layout-v1.2.1.zip
Распакуй print-book-layout в папку навыков проекта (для Codex — .agents/skills/). Прочитай SKILL.md и references/setup.md. Выбери Python 3.10+, проверь Typst 0.15+, Poppler и Tesseract с языком eng. Согласуй со мной установку недостающих программ. Для проверки создай отдельный пример через scripts/init-book.py и собери пробный PDF через scripts/build-book.py. Проверь статус pass в report.json.

После этого предложи план моей книги, покажи первую главу и вариант оформления. Согласуй со мной текст и иллюстрации до сборки. Если изображений нет, предложи описания сцен. Попроси требования типографии. Подготовь PDF и два просмотра через scripts/build-html.py с --manifest и --pdf в разных каталогах. Покажи файлы, отчёт о проверках и то, что нужно просмотреть вручную. Ничего не публикуй без меня.`;
  statusLine.textContent = "";
}
kind.addEventListener("change", compose);
idea.addEventListener("input", compose);
compose();
document.querySelector("[data-copy]").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(promptText.textContent);
    statusLine.textContent = "Запрос скопирован. Вставьте его в чат Codex или Claude Code.";
  } catch {
    document.querySelector("#request").open = true;
    promptText.focus();
    window.getSelection().selectAllChildren(promptText);
    statusLine.textContent = "Выделили запрос. Скопируйте его вручную и вставьте в чат помощника.";
  }
});
