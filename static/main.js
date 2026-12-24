const source = document.querySelector('.product-source');
if (source) {
  const form = source.closest('form');
  const catalog = form.querySelector('#catalog-item');
  const fields = form.querySelector('#new-item');
  const expense = form.querySelector('[value="out"]');
  const submit = form.querySelector('[type="submit"]');
  let previousKind = form.elements.kind.value;

  function showProductFields() {
    const custom = form.elements.source.value === 'new';
    catalog.hidden = custom;
    form.elements.product_id.disabled = custom;
    fields.hidden = !custom;
    fields.disabled = !custom;
    if (custom) previousKind = form.elements.kind.value;
    form.elements.kind.value = custom ? 'in' : previousKind;
    expense.disabled = custom;
    submit.textContent = custom ? 'Добавить и оприходовать' : 'Провести операцию';
  }

  source.addEventListener('change', showProductFields);
  showProductFields();
}

const avatar = document.querySelector('#avatar');
if (avatar) {
  const portrait = document.querySelector('.portrait .avatar');
  const original = portrait.cloneNode(true);
  const remove = avatar.form.elements.remove_avatar;
  const hint = document.querySelector('#photo-hint');
  const formats = hint.textContent;

  function preview() {
    const file = avatar.files[0];
    portrait.replaceChildren(...original.cloneNode(true).childNodes);
    hint.textContent = formats;
    hint.classList.remove('error');
    if (!file) return;
    if (remove) remove.checked = false;
    if (file.size > 5 * 1024 * 1024 || !['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      avatar.value = '';
      hint.textContent = 'Выберите JPG, PNG или WebP до 5 МБ';
      hint.classList.add('error');
      return;
    }
    const image = new Image();
    image.alt = '';
    image.onload = image.onerror = () => {
      URL.revokeObjectURL(image.src);
      if (avatar.files[0] !== file) return;
      if (!image.naturalWidth || image.naturalWidth * image.naturalHeight > 16000000) {
        avatar.value = '';
        preview();
        hint.textContent = image.naturalWidth ? 'Выберите фото до 16 Мп' : 'Не удалось открыть фото';
        hint.classList.add('error');
      }
    };
    image.src = URL.createObjectURL(file);
    portrait.replaceChildren(image);
  }

  avatar.addEventListener('change', preview);
  if (remove) remove.addEventListener('change', () => {
    avatar.value = '';
    preview();
  });
}

const photoDialog = document.querySelector('#photo-dialog');
if (photoDialog) {
  const link = document.querySelector('.enlarge');
  const photo = photoDialog.querySelector('img');
  link.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const file = avatar?.files[0];
    photo.src = file ? URL.createObjectURL(file) : link.href;
    photoDialog.showModal();
  });
  photoDialog.querySelector('button').addEventListener('click', () => photoDialog.close());
  photoDialog.addEventListener('click', event => {
    if (event.target === photoDialog) photoDialog.close();
  });
  photoDialog.addEventListener('close', () => {
    if (photo.src.startsWith('blob:')) URL.revokeObjectURL(photo.src);
    photo.removeAttribute('src');
  });
}

const copy = document.querySelector('#copy-link');
if (copy) {
  copy.addEventListener('click', async () => {
    const link = document.querySelector('#invite-link');
    link.select();
    try {
      await navigator.clipboard.writeText(link.value);
      copy.textContent = 'Скопировано';
      setTimeout(() => copy.textContent = 'Скопировать', 1800);
    } catch {
      copy.textContent = 'Нажмите Ctrl+C';
    }
  });
}

const chart = document.querySelector('#chart');
if (chart) {
  const rows = JSON.parse(chart.dataset.values);
  const incoming = document.querySelector('#incoming');
  const outgoing = document.querySelector('#outgoing');
  const interval = document.querySelector('#interval');
  const totals = [interval.textContent, incoming.textContent, outgoing.textContent];

  function show(row) {
    interval.textContent = row === totals ? totals[0] : row[0] + ', шт.';
    incoming.textContent = row[1];
    outgoing.textContent = row[2];
  }

  function draw() {
    const width = chart.clientWidth;
    const max = Math.max(4, ...rows.flatMap(row => row.slice(1)));
    const step = max > 20 ? Math.ceil(max / 20) * 5 : Math.ceil(max / 4);
    const left = String(step * 4).length * 8 + 14;
    const size = (width - left) / rows.length;
    const bar = Math.min(24, size * 0.34);
    const gap = Math.min(4, size * 0.08);
    const y = number => 192 - number * 44 / step;

    function add(parent, tag, attributes, text = '') {
      const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [key,value] of Object.entries(attributes)) node.setAttribute(key, value);
      node.textContent = text;
      parent.append(node);
      return node;
    }

    chart.replaceChildren();
    const svg = add(chart, 'svg', {width, height:223, role:'group', 'aria-label':'Приход и расход по дням'});
    const pattern = add(svg, 'pattern', {id:'hatch',width:5,height:5,patternUnits:'userSpaceOnUse'});
    add(pattern, 'rect', {width:5,height:5,fill:'var(--stripe)'});
    add(pattern, 'path', {d:'M-1 1L1 -1M0 5L5 0M4 6L6 4',stroke:'var(--outgoing)'});
    for (let i=0; i<=4; i++) {
      const level = y(i * step);
      add(svg,'line',{x1:left,x2:width,y1:level,y2:level,stroke:'var(--line)'});
      add(svg,'text',{x:left-10,y:level+4,'text-anchor':'end'}, i * step);
    }

    const every = Math.max(1, Math.ceil(37 / size));
    rows.forEach((row,i) => {
      const x = left + i * size;
      const mid = x + size / 2;
      const group = add(svg,'g',{tabindex:0, 'aria-label':row[0] + '. Приход ' + row[1] + ', расход ' + row[2]});
      add(group,'rect',{x,y:5,width:size,height:187,class:'highlight'});
      for (const col of [1,2]) {
        const top = y(row[col]);
        add(group,'rect',{x:col===1 ? mid-gap/2-bar : mid+gap/2,y:top,
          width:bar,height:192-top,rx:Math.min(bar/5,3),fill:col===1 ? 'var(--incoming)' : 'url(#hatch)'});
      }
      if ((rows.length-1-i) % every === 0 && mid > left+10) {
        add(group,'text',{x:Math.min(width-16,mid),y:215,'text-anchor':'middle'},row[0]);
      }
      group.onpointerenter = group.onfocus = () => show(row);
      group.onpointerleave = group.onblur = () => show(totals);
    });
  }
  new ResizeObserver(draw).observe(chart);
}
