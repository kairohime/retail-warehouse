// Тема выбирается до загрузки стилей, чтобы фон не мигал между страницами.
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
const themeKey = 'skladno-theme';
let preference;
try {
  preference = localStorage.getItem(themeKey);
} catch {
  // Браузер может запрещать локальное хранение данных.
}

function applyTheme() {
  const theme = preference || (systemTheme.matches ? 'dark' : 'light');
  document.documentElement.dataset.theme = theme;
  for (const button of document.querySelectorAll('[data-theme-choice]')) {
    button.setAttribute('aria-pressed', button.dataset.themeChoice === theme);
  }
}

applyTheme();
systemTheme.addEventListener('change', applyTheme);
window.addEventListener('storage', event => {
  if (event.key === themeKey || event.key === null) {
    preference = event.newValue;
    applyTheme();
  }
});

document.addEventListener('DOMContentLoaded', () => {
  applyTheme();
  for (const button of document.querySelectorAll('[data-theme-choice]')) {
    button.addEventListener('click', () => {
      preference = button.dataset.themeChoice;
      applyTheme();
      try {
        localStorage.setItem(themeKey, preference);
      } catch {
        // Без хранилища выбор действует до перехода на другую страницу.
      }
    });
  }
});
