const toggle = document.querySelector('.screen-toggle');
if (document.fullscreenEnabled) {
  toggle.hidden = false;
  document.addEventListener('fullscreenchange', () => {
    toggle.textContent = document.fullscreenElement ? 'Afslut fuld skærm' : 'Fuld skærm';
  });
  toggle.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      toggle.hidden = true;
    }
  });
}
