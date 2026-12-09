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
