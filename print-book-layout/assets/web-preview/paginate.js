(() => {
  const book = document.querySelector(".book");
  const frame = book.parentElement;
  const maxLeafWidth = parseFloat(getComputedStyle(frame).maxInlineSize);
  const picker = document.querySelector("#book-theme");
  const view = document.querySelector("#book-view");
  const details = new Map(Array.from(document.querySelectorAll("[data-layout]"),
    item => [item.dataset.layout, item]));
  const decimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
  const source = Array.from(book.childNodes).flatMap(node => {
    if (node.nodeType !== Node.ELEMENT_NODE || !node.matches("main")) return [node];
    if (node.id && !book.id) book.id = node.id;
    return Array.from(node.childNodes);
  });
  const blocks = [];
  for (const node of source) {
    if (node.nodeType === Node.ELEMENT_NODE) {
      blocks.push(node);
    } else if (node.nodeType === Node.TEXT_NODE && node.textContent.trim()) {
      const paragraph = document.createElement("p");
      paragraph.append(node.cloneNode());
      blocks.push(paragraph);
    }
  }
  if (!blocks.length) return;

  const contents = book.querySelector('nav[role="doc-toc"]');
  const targets = new Set(Array.from(contents?.querySelectorAll('li > a[href^="#"]') ?? [])
    .filter(link => !link.parentElement.parentElement.parentElement.closest("li"))
    .map(link => link.getAttribute("href").slice(1)));
  const titleIndex = blocks.findIndex(block => block.matches(".book-header, h1:not([id])"));
  const headings = blocks.filter((block, index) => block.matches("h1, h2, h3, h4, h5, h6") &&
    index !== titleIndex && block !== blocks[0]);
  const chapterLevel = headings.map(block => block.tagName).sort()[0];

  function isChapter(block) {
    return block.matches("h1, h2, h3, h4, h5, h6") &&
      (targets.size ? targets.has(block.id) : block.tagName === chapterLevel);
  }

  function isIllustration(block) {
    return block.matches("img, picture, svg") ||
      (block.matches("figure") && block.querySelector("img, picture, svg"));
  }

  function proseLength(block) {
    if (!block?.matches("p, blockquote, ul, ol, dl") || block.querySelector("img, picture, svg")) return 0;
    return block.textContent.match(/[\p{L}\p{N}]+/gu)?.length ?? 0;
  }

  function groupIllustrations() {
    const groups = [];
    for (let index = 0; index < blocks.length; index += 1) {
      const current = blocks[index];
      if (!isIllustration(current)) {
        groups.push([current]);
        continue;
      }

      const figures = [current];
      while (blocks[index + 1] && isIllustration(blocks[index + 1])) {
        figures.push(blocks[++index]);
      }
      const context = [];
      let words = 0;
      while (words < 32 && context.length < 4) {
        const previous = groups.at(-1);
        const length = previous?.length === 1 ? proseLength(previous[0]) : 0;
        if (!length) break;
        context.unshift(groups.pop()[0]);
        words += length;
      }
      if (context.length) {
        groups.push([...context, ...figures]);
      } else {
        while (words < 32 && context.length < 4 && proseLength(blocks[index + 1])) {
          const next = blocks[++index];
          context.push(next);
          words += proseLength(next);
        }
        groups.push([...figures, ...context]);
      }
    }
    return groups;
  }

  const groupedBlocks = groupIllustrations();
  const originalIndex = new Map(blocks.map((block, index) => [block, index]));

  function splitParagraph(paragraph, area, container = area) {
    if (!paragraph.matches("p") || paragraph.querySelector("img, math, svg, br, [id]")) return null;
    const walker = document.createTreeWalker(paragraph, NodeFilter.SHOW_TEXT);
    const breaks = [];
    for (let text = walker.nextNode(); text; text = walker.nextNode()) {
      for (const match of text.data.matchAll(/\s+/gu)) breaks.push([text, match.index + match[0].length]);
    }
    if (breaks.length < 10) return null;

    const range = document.createRange();
    function fragment(index, head) {
      range.selectNodeContents(paragraph);
      if (head) range.setEnd(...breaks[index]);
      else range.setStart(...breaks[index]);
      const part = paragraph.cloneNode(false);
      part.append(range.cloneContents());
      if (!head) {
        part.removeAttribute("id");
        part.dataset.continuation = "";
      }
      return part;
    }

    let low = 4;
    let high = breaks.length - 6;
    let best = -1;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      const sample = fragment(middle, true);
      container.append(sample);
      const fits = area.scrollHeight <= area.clientHeight + 1;
      sample.remove();
      if (fits) {
        best = middle;
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    function lines(part) {
      container.append(part);
      const count = part.offsetHeight / parseFloat(getComputedStyle(part).lineHeight);
      part.remove();
      return Math.round(count);
    }

    while (best >= 4) {
      const start = fragment(best, true);
      if (lines(start) < 2) break;
      const end = fragment(best, false);
      if (lines(end) >= 2) return [start, end];
      best -= 1;
    }
    return null;
  }

  function splitBlock(block, area) {
    if (!block.matches(".book-kept")) return splitParagraph(block, area);
    const first = block.firstElementChild;
    if (first.matches("p")) {
      const remainingWords = Array.from(block.children).slice(1)
        .reduce((count, element) => count + proseLength(element), 0);
      if (remainingWords >= 20 && area.childElementCount) {
        area.append(first);
        const fits = area.scrollHeight <= area.clientHeight + 1;
        first.remove();
        if (fits) return [first, block];
        block.prepend(first);
      }
      const parts = splitParagraph(first, area);
      if (!parts) return null;
      first.replaceWith(parts[1]);
      return [parts[0], block];
    }
    const last = block.lastElementChild;
    if (!last.matches("p")) return null;
    last.remove();
    area.append(block);
    const parts = splitParagraph(last, area, block);
    block.remove();
    block.append(parts ? parts[0] : last);
    return parts ? [block, parts[1]] : null;
  }

  function fitFigure(block, area) {
    const image = block.matches("img") ? block :
      block.querySelector(":scope > img, :scope > figure > img");
    if (!image) return false;
    const width = image.offsetWidth;
    const height = image.offsetHeight;
    const excess = area.scrollHeight - area.clientHeight + 2;
    if (height <= 0 || excess > height * 0.27) return false;
    image.style.setProperty("--fit-width", `${Math.floor(width * (1 - excess / height))}px`);
    if (area.scrollHeight <= area.clientHeight + 1) return true;
    image.style.removeProperty("--fit-width");
    return false;
  }

  function fitSpread() {
    if (document.documentElement.dataset.bookView !== "spread") return;
    const available = frame.getBoundingClientRect().width;
    book.style.setProperty("--spread-leaf", `${Math.min(maxLeafWidth, available)}px`);
    const width = parseFloat(getComputedStyle(book).width);
    book.style.setProperty("--spread-scale", Math.min(1, available / width));
    frame.style.setProperty("--spread-height", `${book.getBoundingClientRect().height}px`);
  }

  function updateDetails() {
    const leaf = book.querySelector(".book-page:not([data-overflow])") ?? book.querySelector(".book-page");
    const chapter = book.querySelector(".chapter-page .book-page-content") ??
      Array.from(book.querySelectorAll(".book-page-content")).find(area => area.querySelector("p:not(figure p)"));
    const paragraph = chapter?.querySelector("p:not(figure p)");
    const regular = getComputedStyle(paragraph ?? leaf);
    const followup = chapter?.querySelector("p + p:not(figure p)");
    const spacing = getComputedStyle(followup ?? paragraph ?? leaf);
    const heading = chapter?.querySelector(":scope > :is(h1, h2, h3, h4, h5, h6)");
    const paper = getComputedStyle(leaf);
    const scale = document.documentElement.dataset.bookView === "spread"
      ? Number(book.style.getPropertyValue("--spread-scale")) : 1;
    const px = value => `${decimal.format(parseFloat(value))} px`;
    const fontSize = value => `${px(value)} / ${decimal.format(parseFloat(value) * 0.75)} пт`;
    const leading = parseFloat(regular.lineHeight);
    const values = {
      font: regular.fontFamily,
      size: fontSize(regular.fontSize),
      leading: Number.isFinite(leading)
        ? `${px(regular.lineHeight)} (×${decimal.format(leading / parseFloat(regular.fontSize))})`
        : "Автоматический",
      heading: heading ? fontSize(getComputedStyle(heading).fontSize) : "—",
      paragraph: `${px(spacing.textIndent)} / ${px(spacing.marginBlockEnd)}`,
      margins: `сверху ${px(paper.paddingTop)} · справа ${px(paper.paddingRight)} · снизу ${px(paper.paddingBottom)} · слева ${px(paper.paddingLeft)}`,
      leaf: `${decimal.format(parseFloat(paper.width))} × ${px(paper.height)}`,
      measure: px(getComputedStyle(chapter ?? leaf.firstElementChild).width),
      count: decimal.format(book.childElementCount),
      scale: `${decimal.format(scale * 100)} %`,
    };
    for (const [key, element] of details) element.textContent = values[key];
  }

  function paginate() {
    const firstVisible = Array.from(book.querySelectorAll("[data-book-block]"))
      .find(node => node.getBoundingClientRect().bottom > 40);
    book.replaceChildren();
    let page;
    let area;
    let number = 0;
    let hasBody = false;

    function startPage(kind = "") {
      const sheet = document.createElement("div");
      sheet.className = "book-sheet";
      page = document.createElement("section");
      page.className = "book-page";
      if (kind) page.classList.add(kind);
      area = document.createElement("div");
      area.className = "book-page-content";
      const folio = document.createElement("footer");
      folio.className = "book-folio";
      page.append(area, folio);
      sheet.append(page);
      book.append(sheet);
      if (hasBody) {
        folio.textContent = ++number;
        folio.setAttribute("aria-label", `Страница ${number}`);
      }
    }

    function place(element) {
      let block = element;
      while (true) {
        if (page.hasAttribute("data-overflow")) startPage();
        area.append(block);
        if (area.scrollHeight <= area.clientHeight + 1 || fitFigure(block, area)) return;
        block.remove();
        const parts = splitBlock(block, area);
        if (parts) {
          area.append(parts[0]);
          block = parts[1];
          startPage();
        } else if (area.childElementCount) {
          startPage();
        } else {
          page.dataset.overflow = "";
          area.append(block);
          return;
        }
      }
    }

    startPage(titleIndex >= 0 ? "title-page" : "");
    for (const group of groupedBlocks) {
      const [original] = group;
      if (original === contents) {
        if (area.childElementCount) startPage("contents-page");
        else page.classList.add("contents-page");
      } else if (isChapter(original)) {
        hasBody = true;
        if (area.childElementCount) startPage("chapter-page");
        else {
          page.classList.replace("title-page", "chapter-page");
          page.classList.add("chapter-page");
          const folio = page.querySelector(".book-folio");
          folio.textContent = ++number;
          folio.setAttribute("aria-label", `Страница ${number}`);
        }
      }
      const elements = group.map(source => {
        const element = source.cloneNode(true);
        element.dataset.bookBlock = originalIndex.get(source);
        return element;
      });
      if (elements.length === 1) {
        place(elements[0]);
      } else {
        const kept = document.createElement("div");
        kept.className = "book-kept";
        kept.append(...elements);
        place(kept);
      }
    }
    fitSpread();
    updateDetails();
    if (firstVisible) {
      const replacement = book.querySelector(`[data-book-block="${firstVisible.dataset.bookBlock}"]`);
      if (replacement && window.scrollY > 50) replacement.scrollIntoView();
    } else if (location.hash) {
      document.getElementById(location.hash.slice(1))?.scrollIntoView();
    }
  }

  picker.addEventListener("change", () => {
    document.documentElement.dataset.bookTheme = picker.value;
    paginate();
  });
  view.addEventListener("change", ({ target }) => {
    const sheet = Array.from(book.children).find(element => element.getBoundingClientRect().bottom > 40);
    const top = sheet?.getBoundingClientRect().top;
    document.documentElement.dataset.bookView = target.value;
    fitSpread();
    updateDetails();
    if (sheet && window.scrollY > 50) window.scrollBy(0, sheet.getBoundingClientRect().top - top);
  });
  paginate();
  let leafWidth = book.firstElementChild.clientWidth;
  let frameWidth = frame.clientWidth;
  new ResizeObserver(() => {
    if (frame.clientWidth !== frameWidth) {
      frameWidth = frame.clientWidth;
      fitSpread();
      updateDetails();
    }
    if (book.firstElementChild.clientWidth !== leafWidth) {
      leafWidth = book.firstElementChild.clientWidth;
      paginate();
    }
  }).observe(frame);
})();
