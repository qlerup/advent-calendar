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
const form = selected.closest('form');
const save = form.querySelector('footer button');
const pending = new Set();
let queue = Promise.resolve();

function updateSave() {
  save.disabled = pending.size > 0;
}

function queueFile(file) {
  const figure = document.createElement('figure');
  figure.className = 'attachment upload-preview';
  const caption = document.createElement('figcaption');
  caption.textContent = file.name;
  let previewUrl;
  if (/^(image|video)\//.test(file.type)) {
    const isImage = file.type.startsWith('image/');
    const preview = document.createElement(isImage ? 'img' : 'video');
    previewUrl = URL.createObjectURL(file);
    preview.src = previewUrl;
    if (isImage) preview.alt = file.name;
    else {
      preview.controls = true;
      preview.playsInline = true;
      preview.preload = 'metadata';
    }
    figure.append(preview);
  }
  const progress = document.createElement('progress');
  progress.max = 100;
  progress.value = 0;
  progress.setAttribute('aria-label', 'Upload af ' + file.name);
  const status = document.createElement('span');
  status.textContent = 'Venter på upload';
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.textContent = 'Fjern';
  const retry = document.createElement('button');
  retry.type = 'button';
  retry.hidden = true;
  retry.textContent = 'Prøv igen';
  figure.append(caption, progress, status, retry, remove);
  selected.append(figure);
  pending.add(figure);
  updateSave();

  let finish;
  let removed = false;
  const upload = new tus.Upload(file, {
    endpoint: form.dataset.uploadUrl,
    metadata: {filename: file.name},
    chunkSize: 2 * 1024 * 1024,
    overridePatchMethod: true,
    storeFingerprintForResuming: false,
    retryDelays: [0, 1000, 2500, 5000],
    headers: {'X-CSRF-Token': form.elements.csrf.value},
    onProgress(sent, total) {
      progress.value = total ? Math.floor(sent * 100 / total) : 0;
      status.textContent = 'Uploader · ' + progress.value + ' %';
    },
    onSuccess() {
      if (!removed) {
        const id = document.createElement('input');
        id.type = 'hidden';
        id.name = 'uploaded';
        id.value = new URL(upload.url, location.href).pathname.split('/').pop();
        figure.append(id);
        progress.value = 100;
        status.textContent = 'Uploadet · klar til at gemme';
        pending.delete(figure);
        updateSave();
      }
      finish();
    },
    onError() {
      status.textContent = 'Upload mislykkedes';
      retry.hidden = false;
      finish();
    }
  });
  function enqueue() {
    retry.hidden = true;
    queue = queue.then(() => {
      if (removed) return;
      return new Promise(resolve => {
        finish = resolve;
        upload.start();
      });
    });
  }
  retry.addEventListener('click', enqueue);
  remove.addEventListener('click', async () => {
    removed = true;
    await upload.abort();
    if (finish) finish();
    pending.delete(figure);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    figure.remove();
    updateSave();
  });
  enqueue();
}

for (const input of form.querySelectorAll('input[type=file]')) {
  input.addEventListener('change', () => {
    for (const file of input.files) queueFile(file);
    input.value = '';
  });
}
form.addEventListener('submit', event => {
  if (pending.size) event.preventDefault();
});
