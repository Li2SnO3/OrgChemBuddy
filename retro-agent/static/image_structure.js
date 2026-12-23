/* One review session owns the original image, crop, requests and insertion point. */
(() => {
  'use strict';
  const el = name => document.getElementById('osra-' + name);
  const dialog = document.getElementById('osra');
  const route = document.getElementById('route');
  const canvas = el('source'), ctx = canvas.getContext('2d');
  const editor = el('drawing'), field = el('smiles'), insert = el('insert'), next = el('next');
  const chain = [];
  let ready = false, waiting, requiresCrop = false;
  let original, file, crop, start, cursor, before, approved, timer, controller, revision = 0;

  function status(message, state = 'info') {
    el('status').dataset.state = state;
    el('status').textContent = message;
  }

  function invalidate(label = '等待识别', keepDrawing = false) {
    ++revision;
    clearTimeout(timer);
    controller?.abort();
    waiting = approved = null;
    el('assist').hidden = true;
    insert.disabled = next.disabled = true;
    el('method').textContent = '';
    el('pending').textContent = label;
    el('retry').disabled = requiresCrop && !crop;
    if (ready && !keepDrawing) editor.contentWindow.displayStructure('');
    return revision;
  }

  function open() {
    if (dialog.open) return;
    before = route.value;
    cursor = route.selectionEnd;
    dialog.showModal();
  }

  dialog.addEventListener('close', () => {
    invalidate();
    status('');
    start = crop = original = file = null;
    ready = requiresCrop = false;
    editor.src = 'about:blank';
    chain.length = 0;
    renderChain();
    dialog.classList.remove('has-image');
    canvas.width = canvas.height = 0;
    field.value = '';
    el('work').hidden = el('retry').hidden = el('reset').hidden = true;
    el('choose').hidden = false;
    el('draw').hidden = false;
  });
  el('open').onclick = open;
  el('close').onclick = () => dialog.close();
  el('choose').onclick = el('replace').onclick = () => el('file').click();
  el('file').onchange = event => {
    const chosen = event.target.files[0];
    event.target.value = '';
    if (chosen) load(chosen);
  };

  function paint(box = crop) {
    ctx.drawImage(original, 0, 0);
    if (!box) return;
    const {x, y, w, h} = box;
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, canvas.width, canvas.height);
    ctx.rect(x, y, w, h);
    ctx.fillStyle = 'rgba(12,37,65,.46)';
    ctx.fill('evenodd');
    ctx.strokeStyle = '#1270cf';
    ctx.lineWidth = Math.max(1, 2 * canvas.width / canvas.clientWidth);
    ctx.strokeRect(x, y, w, h);
    ctx.restore();
  }

  async function load(chosen) {
    open();
    if (!['127.0.0.1', '[::1]', 'localhost'].includes(location.hostname)) {
      status('请在运行 OrgChemBuddy 的本机打开识别窗口。未发送图片。', 'error');
      return;
    }
    const id = invalidate();
    field.value = '';
    original = file = crop = start = null;
    el('work').hidden = el('retry').hidden = true;
    el('choose').hidden = false;
    el('draw').hidden = true;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(chosen.type) ||
        !chosen.size || chosen.size > 10 * 1024 * 1024) {
      status('请选择 10 MB 以内的 PNG、JPG 或 WebP 图片。', 'error');
      return;
    }
    const url = URL.createObjectURL(chosen), image = new Image();
    try {
      image.src = url;
      await image.decode();
      if (revision !== id || !dialog.open) return;
      const w = image.naturalWidth, h = image.naturalHeight;
      if (w * h > 16000000 || Math.max(w, h) > 8192) {
        status('图片太大，请先裁剪到 1600 万像素以内，长边不超过 8192 像素。', 'error');
        return;
      }
      file = chosen;
      original = image;
      start = crop = null;
      dialog.classList.add('has-image');
      el('work').hidden = el('retry').hidden = false;
      el('choose').hidden = el('reset').hidden = true;
      el('frame').classList.remove('zoomed');
      el('zoom').textContent = '放大';
      if (!ready) editor.src = '/static/jsme_draw.html?role=inline';
      canvas.width = w;
      canvas.height = h;
      paint();
      // Wide textbook strips often contain several molecules. Keep the full image
      // in the browser until the user has marked the region to recognize.
      requiresCrop = w / h >= 2.8;
      if (requiresCrop) promptCrop();
      else recognize();
    } catch {
      if (id === revision) status('图片无法打开，请换一张清晰的结构图。', 'error');
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function position(event) {
    const rect = canvas.getBoundingClientRect();
    const axis = (v, span, n) => Math.round(Math.max(0, Math.min(1, v / span)) * n);
    return {x: axis(event.clientX - rect.left, rect.width, canvas.width),
            y: axis(event.clientY - rect.top, rect.height, canvas.height)};
  }
  function bounds(event) {
    const end = position(event);
    return {x: Math.min(start.x, end.x), y: Math.min(start.y, end.y),
            w: Math.abs(start.x - end.x), h: Math.abs(start.y - end.y)};
  }
  canvas.onpointerdown = event => {
    if (!event.isPrimary || event.button !== 0 || !original) return;
    start = position(event);
    canvas.setPointerCapture(event.pointerId);
  };
  canvas.onpointermove = event => {
    if (start && event.isPrimary) paint(bounds(event));
  };
  canvas.onpointerup = event => {
    if (!start || !event.isPrimary) return;
    const box = bounds(event);
    start = null;
    if (box.w < 24 || box.h < 24) return paint();
    crop = box;
    el('reset').hidden = false;
    paint();
    field.value = '';
    recognize();
  };
  canvas.onpointercancel = () => { start = null; if (original) paint(); };
  el('zoom').onclick = () => {
    el('zoom').textContent = el('frame').classList.toggle('zoomed') ? '适应窗口' : '放大';
    paint();
  };
  function promptCrop() {
    invalidate('请在左侧框选，或直接在画板绘制');
    status('这是长图或含有多个结构。请拖框选中一个完整分子，避开箭头和反应条件。');
  }
  el('reset').onclick = () => {
    start = crop = null;
    field.value = '';
    el('reset').hidden = true;
    paint();
    if (requiresCrop) promptCrop();
    else recognize();
  };

  function selectedFile() {
    if (!crop) return file;
    const {x, y, w, h} = crop;
    const cut = document.createElement('canvas');
    cut.width = w;
    cut.height = h;
    cut.getContext('2d').drawImage(original, x, y, w, h, 0, 0, w, h);
    return new Promise(resolve => cut.toBlob(resolve, 'image/png'));
  }

  const checkOptions = smiles => ({
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({smiles})
  });
  async function post(path, options, signal) {
    const response = await fetch('/api/mechanism/' + path,
      {...options, method: 'POST', signal, mode: 'same-origin', redirect: 'error'});
    const data = await response.json();
    if (!response.ok || !data.ok || !data.smiles || !data.svg) {
      const error = new Error(data.error || data.detail || '无法确认单个结构，请重新框选或在右侧绘制。');
      error.draft = data.draft_molblock;
      error.draftSmiles = data.draft_smiles;
      error.canAssist = data.can_assist;
      throw error;
    }
    return data;
  }
  function failed(id, error, source) {
    if (id !== revision) return;
    if (source === 'image' && !crop && /多个结构|分开的区域|反应式/.test(error.message)) requiresCrop = true;
    el('assist').hidden = !error.canAssist || (requiresCrop && !crop);
    el('retry').disabled = requiresCrop && !crop;
    el('pending').textContent = '可直接在右侧画板上修正';
    status(error instanceof TypeError ? '本机服务不可用，请重试。' : error.message, 'error');
  }
  async function review(id, data, source, signal) {
    if (id !== revision) return;
    if (!ready) {
      waiting = {id, data, source, signal};
      el('pending').textContent = '正在加载 JSME…';
      return;
    }
    const editorWindow = editor.contentWindow;
    const shown = source === 'drawing' ? editorWindow.currentSmiles() :
      editorWindow.displayStructure(data.molblock);
    if (!shown) throw new Error('画板未能载入该结构，请直接在右侧绘制。');
    // JSME and RDKit can serialize the same graph differently. Check the graph
    // after loading rather than approving an unseen or altered candidate.
    if (source !== 'drawing' && shown !== data.smiles) {
      const roundTrip = await post('structure-preview', checkOptions(shown), signal);
      if (id !== revision) return;
      if (roundTrip.smiles !== data.smiles) {
        throw new Error('画板显示与原始结构不一致，请检查电荷、立体构型或键级后手动修正。');
      }
    }
    if (id !== revision || editorWindow.currentSmiles() !== shown) return;
    if (source !== 'text') field.value = data.smiles;
    approved = {smiles: data.smiles, svg: data.svg, shown};
    el('method').textContent = source === 'image' ? 'OSRA · 待核对' :
      source === 'assist' ? '本机模型 · 请核对' : 'RDKit · 已校验格式';
    el('pending').textContent = 'JSME 编辑器 · 可直接修改原子和化学键';
    status(data.warnings.join(' '), 'warning');
    insert.disabled = next.disabled = false;
  }
  async function request(id, options, source) {
    if (id !== revision) return;
    controller = new AbortController();
    const {signal} = controller;
    try {
      const path = source === 'image' ? 'image-to-structure' :
        source === 'assist' ? 'image-to-structure?assist=true' : 'structure-preview';
      const data = await post(path, options, signal);
      await review(id, data, source, signal);
    } catch (error) {
      if (id === revision && error.draft && source !== 'drawing') {
        if (source !== 'text' && error.draftSmiles) field.value = error.draftSmiles;
        if (ready) editor.contentWindow.displayStructure(error.draft);
        else waiting = {id, draft: error.draft};
      }
      failed(id, error, source);
    } finally {
      if (id === revision) el('retry').disabled = requiresCrop && !crop;
    }
  }
  async function recognize(assist = false) {
    if (!original) return;
    if (!crop && requiresCrop) return promptCrop();
    const id = invalidate('识别中…', assist);
    if (!assist) field.value = '';
    el('retry').disabled = true;
    status(assist ? '本机模型正在复读单个分子，约需几十秒。也可直接在画板修改。' : '正在本机识别单个分子并校验结构…');
    const blob = await selectedFile();
    if (id !== revision) return;
    if (!blob || blob.size > 10 * 1024 * 1024) {
      failed(id, new Error('选区无法读取或大于 10 MB，请重新框选。'));
      return;
    }
    const form = new FormData();
    form.append('file', blob, 'structure');
    await request(id, {body: form}, assist ? 'assist' : 'image');
  }
  el('retry').onclick = () => recognize();
  el('assist').onclick = () => recognize(true);
  function validate(source) {
    const value = field.value.trim();
    const id = invalidate(value ? '正在校验…' : '在画板绘制，或框选一个分子', source === 'drawing');
    status('');
    if (value) timer = setTimeout(() => request(id, checkOptions(value), source), 240);
  }
  field.oninput = () => validate('text');
  el('clear').onclick = () => {
    field.value = '';
    validate('text');
  };
  el('draw').onclick = () => {
    dialog.close();
    route.setSelectionRange(cursor, cursor);
    document.getElementById('draw').click();
  };
  window.addEventListener('message', event => {
    if (!dialog.open || event.source !== editor.contentWindow || event.origin !== location.origin) return;
    const data = event.data || {};
    if (data.type === 'jsme-ready') {
      ready = true;
      if (waiting) {
        const job = waiting;
        waiting = null;
        if (job.draft) { editor.contentWindow.displayStructure(job.draft); return; }
        review(job.id, job.data, job.source, job.signal).catch(error => failed(job.id, error));
      }
    } else if (data.type === 'jsme-error') {
      invalidate('JSME 未加载');
      status('画板未能加载，请重新打开识别窗口。', 'error');
    } else if (data.type === 'jsme-edit' && ready &&
               data.smiles === editor.contentWindow.currentSmiles()) {
      field.value = data.smiles.replace(/\[R\]/g, '*');
      validate('drawing');
    }
  });

  function renderChain() {
    const list = el('chain');
    list.replaceChildren();
    el('queue').hidden = !chain.length;
    insert.textContent = chain.length ? '插入整条路线' : '确认插入';
    for (const item of chain) {
      const figure = document.createElement('figure');
      const img = document.createElement('img'), caption = document.createElement('figcaption');
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(item.svg);
      img.alt = caption.textContent = figure.title = item.smiles;
      figure.append(img, caption);
      list.append(figure, '→');
    }
    list.scrollLeft = list.scrollWidth;
  }
  function current() {
    return approved && ready && approved.shown === editor.contentWindow.currentSmiles();
  }
  next.onclick = () => {
    if (!current()) return;
    chain.push(approved);
    renderChain();
    field.value = '';
    start = crop = null;
    el('reset').hidden = true;
    paint();
    invalidate('框选或绘制下一个分子');
    status('已保留 ' + chain.length + ' 个分子。请继续框选或更换图片，最后一步点「插入整条路线」。');
  };
  el('undo').onclick = () => {
    if (!chain.length) return;
    field.value = chain.pop().smiles;
    renderChain();
    validate('text');
  };
  insert.onclick = () => {
    if (!current()) return;
    const molecules = [...chain, approved].map(item => item.smiles);
    const pos = route.value === before ? cursor : route.value.length;
    dialog.close();
    route.setSelectionRange(pos, pos);
    for (const molecule of molecules) _knownSmiles.add(molecule);
    _insertSmilesAtCursor(molecules.join('→'));
    const end = route.selectionEnd;
    if (molecules.length === 1) _showSmilesPreview(molecules[0], end - molecules[0].length, end);
    else {
      _hideSmilesPreview(false);
      setMsg('已插入 ' + molecules.length + ' 个分子。核对顺序后再选择设计方式。', true);
    }
  };

  document.addEventListener('paste', event => {
    if (!dialog.open && event.target !== route) return;
    const image = Array.from(event.clipboardData?.files || []).find(item => item.type.startsWith('image/'));
    if (!image) return;
    event.preventDefault();
    load(image);
  });
  dialog.ondragover = event => {
    event.preventDefault();
    dialog.classList.add('oi-drop');
  };
  dialog.ondragleave = () => dialog.classList.remove('oi-drop');
  dialog.ondrop = event => {
    event.preventDefault();
    dialog.classList.remove('oi-drop');
    if (event.dataTransfer.files[0]) load(event.dataTransfer.files[0]);
  };
})();
