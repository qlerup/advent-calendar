const board = document.querySelector('.paper-board');
const dialog = document.querySelector('#door-dialog');
const body = dialog.querySelector('.dialog-content');
let opening = false;
let opener;
const scratch = board.classList.contains('scratch-board');

if (scratch && dialog.showModal) {
  for (const field of board.querySelectorAll('a.flap:not(.revealed), a.flap[data-foil]')) enableScratching(field);
}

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
  if (scratch && !door.classList.contains('revealed') && event.detail !== 0) return;
  openDoor(door);
});

async function openDoor(door, foilSnapshot) {
  if (opening || dialog.open) return;
  opening = true;
  opener = door;
  try {
    const response = await fetch(door.href, foilSnapshot ? {
      method:'POST', body:new URLSearchParams({csrf:dialog.dataset.csrf, foil:foilSnapshot})
    } : {});
    if (!response.ok) throw new Error();
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const heading = page.querySelector('.screen-door h1');
    const content = page.querySelector('.door-content');
    if (!heading || !content) throw new Error();
    dialog.querySelector('h2').textContent = heading.textContent;
    body.replaceChildren(content);
    const animate = door.animate && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (animate && !scratch && !door.classList.contains('revealed')) await swingOpen(door, door.getBoundingClientRect());
    door.classList.add('revealed');
    if (foilSnapshot) door.dataset.foil = foilSnapshot;
    if (!door.dataset.foil) door.querySelector('canvas')?.remove();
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
}

function enableScratching(field) {
  const foil = document.createElement('canvas');
  foil.setAttribute('aria-hidden', 'true');
  field.prepend(foil);
  const ctx = foil.getContext('2d', {willReadFrequently:true});
  let pointer = null;
  let last;

  function reset() {
    // Sample a small foil surface; the completion threshold measures actual erased area.
    const rect = field.getBoundingClientRect();
    foil.width = Math.max(24, Math.round(100 * rect.width / Math.max(rect.width, rect.height, 1)));
    foil.height = Math.max(24, Math.round(100 * rect.height / Math.max(rect.width, rect.height, 1)));
    const saved = field.dataset.foil && atob(field.dataset.foil);
    if (saved) {
      foil.width = saved.charCodeAt(0);
      foil.height = saved.charCodeAt(1);
    }
    const silver = ctx.createLinearGradient(0, 0, foil.width, foil.height);
    silver.addColorStop(0, '#9ba6a2');
    silver.addColorStop(.45, '#e1e6e2');
    silver.addColorStop(1, '#98a4a0');
    ctx.fillStyle = silver;
    ctx.fillRect(0, 0, foil.width, foil.height);
    if (saved) {
      const image = ctx.getImageData(0,0,foil.width,foil.height);
      for (let i=0; i<foil.width*foil.height; i++) image.data[4*i+3] = saved.charCodeAt(i+2);
      ctx.putImageData(image,0,0);
    }
    ctx.globalCompositeOperation = 'destination-out';
    ctx.lineCap = 'round';
  }
  reset();
  if (field.classList.contains('revealed')) return;
  function rub(event) {
    const rect = foil.getBoundingClientRect();
    const x = (event.clientX - rect.left) * foil.width / rect.width;
    const y = (event.clientY - rect.top) * foil.height / rect.height;
    const radius = Math.max(2.5, Math.min(foil.width, foil.height) * .085);
    ctx.lineWidth = radius * 2;
    ctx.beginPath();
    ctx.moveTo(last.x, last.y);
    ctx.lineTo(x,y);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(x,y,radius,0,Math.PI*2);
    ctx.fill();
    last = {x,y};
    const pixels = ctx.getImageData(0,0,foil.width,foil.height).data;
    let cleared = 0;
    for (let i=3; i<pixels.length; i+=4) if (pixels[i]<128) cleared++;
    if (cleared >= foil.width * foil.height * .80) {
      pointer = null;
      const snapshot = new Uint8Array(2 + foil.width*foil.height);
      snapshot.set([foil.width,foil.height]);
      for (let i=2; i<snapshot.length; i++) snapshot[i] = pixels[4*(i-2)+3];
      openDoor(field, btoa(String.fromCharCode(...snapshot)));
    }
  }
  field.addEventListener('pointerdown', event => {
    if (field.classList.contains('revealed') || event.button !== 0 || !event.isPrimary || opening || dialog.open || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    field.focus({preventScroll:true});
    field.setPointerCapture(event.pointerId);
    pointer = event.pointerId;
    const rect = foil.getBoundingClientRect();
    last = {x:(event.clientX-rect.left)*foil.width/rect.width,y:(event.clientY-rect.top)*foil.height/rect.height};
    rub(event);
  });
  field.addEventListener('pointermove', event => {
    if (pointer === event.pointerId && !opening && !dialog.open) rub(event);
  });
  field.addEventListener('lostpointercapture', () => { pointer = null; });
  field.addEventListener('dragstart', event => event.preventDefault());
}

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
