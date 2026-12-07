for (const button of document.querySelectorAll('[data-panel]')) {
  const panel = document.getElementById(button.dataset.panel);
  const field = panel.querySelector('input, textarea');
  panel.hidden = !field.value;
  button.setAttribute('aria-controls', panel.id);
  button.setAttribute('aria-expanded', String(!panel.hidden));
  button.addEventListener('click', () => {
    panel.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    field.focus();
  });
}

const selected = document.getElementById('selected');
const pickers = document.querySelectorAll('.picker');
const urls = [];
for (const picker of pickers) {
  picker.addEventListener('change', () => {
    selected.replaceChildren();
    urls.splice(0).forEach(url => URL.revokeObjectURL(url));
    for (const input of pickers) {
      for (const file of input.files) {
        const figure = document.createElement('figure');
        figure.className = 'attachment';
        const caption = document.createElement('figcaption');
        caption.textContent = file.name;
        if (/^(image|video)\//.test(file.type)) {
          const image = file.type.startsWith('image/');
          const preview = document.createElement(image ? 'img' : 'video');
          preview.src = URL.createObjectURL(file);
          urls.push(preview.src);
          if (image) preview.alt = file.name;
          else {
            preview.controls = true;
            preview.playsInline = true;
            preview.preload = 'metadata';
          }
          figure.append(preview);
        }
        figure.append(caption);
        selected.append(figure);
      }
    }
  });
}
