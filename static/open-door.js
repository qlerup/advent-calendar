const board = document.querySelector('.paper-board');
let opening = false;

board.addEventListener('click', async event => {
  const door = event.target.closest('a.flap');
  if (!door || event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
      event.metaKey || event.shiftKey || event.altKey) return;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches || !door.animate) return;
  event.preventDefault();
  if (opening) return;
  opening = true;
  const destination = door.href;
  try {
    // Load only the chosen door, using the same authenticated route as its link.
    const response = await fetch(destination);
    if (!response.ok) throw new Error('Door unavailable');
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const content = page.querySelector('.screen-door');
    if (!content) throw new Error('Door unavailable');
    content.querySelectorAll('script').forEach(script => script.remove());
    const bounds = door.getBoundingClientRect();
    const panel = document.createElement('div');
    panel.className = 'door-reveal';
    panel.inert = true;
    panel.append(content);
    document.body.append(panel);
    const viewport = panel.getBoundingClientRect();
    const start = `translate(${bounds.x}px, ${bounds.y}px) scale(${bounds.width / viewport.width}, ${bounds.height / viewport.height})`;
    panel.style.transform = start;

    const face = document.createElement('div');
    face.className = 'opening-face';
    Object.assign(face.style, {
      left: bounds.x + 'px', top: bounds.y + 'px', width: bounds.width + 'px',
      height: bounds.height + 'px', borderRadius: getComputedStyle(door).borderRadius
    });
    face.inert = true;
    const cover = board.querySelector('.cover-image');
    if (cover) {
      const photo = cover.cloneNode();
      const imageBounds = cover.getBoundingClientRect();
      Object.assign(photo.style, {
        left: (imageBounds.x - bounds.x) + 'px', top: (imageBounds.y - bounds.y) + 'px',
        width: imageBounds.width + 'px', height: imageBounds.height + 'px'
      });
      face.append(photo);
      face.classList.add('illustrated');
    }
    for (const label of door.children) face.append(label.cloneNode(true));
    document.body.append(face);
    await face.animate([
      {transform:'perspective(900px) rotateY(0deg)'},
      {transform:'perspective(900px) rotateY(-100deg)'}
    ], {duration:520, easing:'ease-in-out', fill:'forwards'}).finished;
    face.remove();
    await panel.animate([{transform:start}, {transform:'none'}],
      {duration:480, easing:'cubic-bezier(.25,.8,.25,1)', fill:'forwards'}).finished;
  } catch {
    // Let normal navigation handle expired sessions and interrupted animations.
  }
  location.assign(destination);
});

window.addEventListener('pageshow', () => {
  opening = false;
  document.querySelectorAll('.door-reveal,.opening-face').forEach(element => element.remove());
});
