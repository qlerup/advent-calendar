const board = document.querySelector('.paper-board');
const dialog = document.querySelector('#door-dialog');
const body = dialog.querySelector('.dialog-content');
let opening = false;
let opener;

dialog.querySelector('button').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', event => {
  if (event.target !== dialog) return;
  const rect = dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
});
dialog.addEventListener('close', () => {
  body.replaceChildren();
  opener?.querySelector('.opening-hinge')?.remove();
  opener?.classList.remove('flap-open');
  opener?.focus({preventScroll:true});
});

board.addEventListener('click', async event => {
  const door = event.target.closest('a.flap');
  if (!door || event.defaultPrevented || event.button !== 0 || event.ctrlKey ||
      event.metaKey || event.shiftKey || event.altKey || !dialog.showModal) return;
  event.preventDefault();
  if (opening || dialog.open) return;
  opening = true;
  opener = door;
  try {
    const response = await fetch(door.href);
    if (!response.ok) throw new Error();
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const heading = page.querySelector('.screen-door h1');
    const content = page.querySelector('.door-content');
    if (!heading || !content) throw new Error();
    dialog.querySelector('h2').textContent = heading.textContent;
    body.replaceChildren(content);
    const animate = door.animate && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (animate) await swingOpen(door, door.getBoundingClientRect());
    const from = door.getBoundingClientRect();
    dialog.showModal();
    body.scrollTop = 0;
    if (animate) {
      const to = dialog.getBoundingClientRect();
      const transform = `translate(${from.left-to.left}px,${from.top-to.top}px) scale(${from.width/to.width},${from.height/to.height})`;
      dialog.animate([{transform}, {transform:'none'}], {duration:800, easing:'ease-in-out'});
    }
  } catch {
    dialog.querySelector('h2').textContent = door.getAttribute('aria-label');
    body.textContent = 'Lågen kunne ikke hentes. Luk vinduet, og prøv igen.';
    if (!dialog.open) dialog.showModal();
  } finally {
    opening = false;
  }
});

async function swingOpen(door, bounds) {
  const hinge = document.createElement('div');
  hinge.className = 'opening-hinge';
  hinge.inert = true;
  const rightSpace = document.documentElement.clientWidth - bounds.right;
  const foldRight = bounds.left < bounds.width && rightSpace > bounds.left;
  hinge.style.transformOrigin = foldRight ? 'right center' : 'left center';
  const face = document.createElement('div');
  face.className = 'opening-face';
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
  const back = document.createElement('div');
  back.className = 'opening-back';
  hinge.append(face, back);
  door.append(hinge);
  door.classList.add('flap-open');
  const perspective = Math.max(900, bounds.width * 3);
  await hinge.animate([
    {transform:`perspective(${perspective}px) rotateY(0deg)`},
    {transform:`perspective(${perspective}px) rotateY(${foldRight ? 180 : -180}deg)`}
  ], {duration:1100, endDelay:1000, easing:'ease-in-out', fill:'forwards'}).finished;
}
