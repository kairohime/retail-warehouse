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

// Данные графика в формате [дата, приход, расход].
const chart = document.querySelector('#chart');
if (chart) {
  const period = document.querySelector('select[name=days]');
  period.addEventListener('change', () => period.form.submit());
  const rows = JSON.parse(chart.dataset.values);
  const namespace = 'http://www.w3.org/2000/svg';

  function draw() {
    const width = chart.clientWidth;
    const height = 206;
    const svg = document.createElementNS(namespace, 'svg');
    svg.setAttribute('width', width);
    svg.setAttribute('height', height);
    chart.replaceChildren(svg);

    function add(tag, attributes, text = '') {
      const element = document.createElementNS(namespace, tag);
      for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
      element.textContent = text;
      svg.append(element);
      return element;
    }

    const max = Math.max(4, ...rows.map(row => Math.max(row[1], row[2])));
    const step = Math.ceil(max / 4 / (max > 20 ? 5 : 1)) * (max > 20 ? 5 : 1);
    const left = String(step * 4).length * 8 + 14;
    const x = i => left + i * (width - left - 18) / (rows.length - 1);
    const y = value => 174 - value * 40 / step;

    for (let i = 0; i <= 4; i++) {
      const level = y(i * step);
      add('line', {x1:left, x2:width-18, y1:level, y2:level, stroke:'var(--border)', 'stroke-dasharray':'4 4'});
      add('text', {x:left-12, y:level+4, 'text-anchor':'end'}, i * step);
    }

    // Две линии на одной шкале. Между точками делаю плавный переход.
    for (const column of [1, 2]) {
      const color = column === 1 ? 'var(--incoming)' : 'var(--outgoing)';
      const gradient = add('linearGradient', {id:'fill'+column, x1:0, y1:0, x2:0, y2:1});
      for (const offset of [0, 1]) {
        gradient.append(add('stop', {offset, 'stop-color':color, 'stop-opacity':offset ? 0 : 0.16}));
      }
      let path = 'M' + left + ' ' + y(rows[0][column]);
      for (let i = 1; i < rows.length; i++) {
        const mid = (x(i-1) + x(i))/2;
        const previous = y(rows[i-1][column]);
        const current = y(rows[i][column]);
        path += ' C' + mid + ' ' + previous + ' ' + mid + ' ' + current + ' ' + x(i) + ' ' + current;
      }
      add('path', {d:path+' V174 H'+left+' Z', fill:'url(#fill'+column+')'});
      add('path', {d:path, stroke:color, 'stroke-width':2.8, fill:'none'});
      if (rows.length === 7) rows.forEach((row,i) => {
        add('circle', {cx:x(i), cy:y(row[column]), r:4, fill:color, stroke:'var(--surface)', 'stroke-width':1.6});
      });
    }
    const interval = Math.ceil(rows.length * 52 / (width-left));
    rows.forEach((row,i) => {
      if ((rows.length-1-i) % interval === 0)
        add('text', {x:x(i), y:200, 'text-anchor':'middle'}, row[0]);
      const region = add('rect', {x:x(i)-(x(1)-left)/2, y:0, width:x(1)-left, height:180, fill:'transparent'});
      region.append(add('title', {}, row[0] + ' · Приход ' + row[1] + ' · Расход ' + row[2]));
    });
  }
  new ResizeObserver(draw).observe(chart);
}
