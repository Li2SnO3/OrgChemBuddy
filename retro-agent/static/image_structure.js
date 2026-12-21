/* One review session owns the original image, crop, requests and insertion point. */
(() => {
  'use strict';
  const el = name => document.getElementById('osra-' + name);
  const dialog = document.getElementById('osra');
  const route = document.getElementById('route');
  const canvas = el('source'), ctx = canvas.getContext('2d');
  const editor = el('editor'), field = el('smiles'), confirm = el('insert');
  let original, file, crop, start, cursor, before, approved, timer, controller, revision = 0;

  function status(message, state = 'info') {
    el('status').dataset.state = state;
    el('status').textContent = message;
  }

  function invalidate(label = '等待识别') {
    ++revision;
    clearTimeout(timer);
    controller?.abort();
    approved = '';
    confirm.disabled = true;
    el('method').textContent = '';
    el('preview').hidden = true;
    el('preview').removeAttribute('src');
    el('pending').textContent = label;
    el('pending').hidden = false;
    el('retry').disabled = false;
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
    canvas.width = canvas.height = 0;
    field.value = '';
    el('work').hidden = el('retry').hidden = el('reset').hidden = true;
    el('choose').hidden = false;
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
    const id = invalidate();
    field.value = '';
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
      el('work').hidden = el('retry').hidden = false;
      el('choose').hidden = el('reset').hidden = true;
      canvas.width = w;
      canvas.height = h;
      paint();
      recognize();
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
    invalidate('已选取区域');
    status('已框选区域。点击「重新识别」检查选中的分子。');
  };
  canvas.onpointercancel = () => { start = null; if (original) paint(); };
  el('reset').onclick = () => {
    crop = null;
    el('reset').hidden = true;
    paint();
    recognize();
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

  async function request(id, path, options, manual) {
    if (id !== revision) return;
    controller = new AbortController();
    try {
      const resp = await fetch('/api/mechanism/' + path, {...options, method: 'POST', signal: controller.signal});
      const data = await resp.json();
      if (id !== revision) return;
      if (!resp.ok || !data.ok || !data.smiles || !data.svg) {
        el('pending').textContent = manual ? '请检查 SMILES' : '未能确认结构';
        status(data.error || data.detail || '暂时无法识别，请重新尝试。', 'error');
        return;
      }
      if (!manual) field.value = data.smiles;
      const preview = el('preview');
      preview.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(data.svg);
      await preview.decode();
      if (id !== revision) return;
      approved = data.smiles;
      preview.hidden = false;
      el('pending').hidden = true;
      el('method').textContent = manual ? '手动校验 · RDKit' : 'OSRA · 待核对';
      status(data.warnings.join(' '), 'warning');
      confirm.disabled = false;
    } catch {
      if (id !== revision) return;
      el('pending').textContent = '预览不可用';
      status('无法完成结构预览，请检查服务后重试。', 'error');
    } finally {
      if (id === revision) el('retry').disabled = false;
    }
  }

  async function recognize() {
    if (!original) return;
    const id = invalidate('识别中…');
    field.value = '';
    el('retry').disabled = true;
    status('正在识别结构并用 RDKit 校验…');
    const blob = await selectedFile();
    if (id !== revision) return;
    if (!blob) {
      invalidate();
      status('未能读取选区，请重新框选。', 'error');
      return;
    }
    const data = new FormData();
    data.append('file', blob, 'structure');
    await request(id, 'image-to-structure', {body: data}, false);
  }
  el('retry').onclick = recognize;
  field.oninput = () => {
    const smiles = field.value.trim();
    const id = invalidate(smiles ? '校验中…' : '等待输入');
    status('');
    if (smiles) timer = setTimeout(() => request(id, 'structure-preview', {
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({smiles})
    }, true), 350);
  };

  el('draw').onclick = () => {
    if (!original) {
      dialog.close();
      route.setSelectionRange(cursor, cursor);
      document.getElementById("draw").click();
      return;
    }
    invalidate();
    editor.showModal();
    el('drawing').src = '/static/jsme_draw.html?role=image-review#smiles=' + encodeURIComponent(field.value);
  };
  window.addEventListener('message', event => {
    if (!editor.open || event.source !== el('drawing').contentWindow || event.origin !== location.origin) return;
    const data = event.data || {};
    if (data.type === 'jsme-smiles' && data.smiles) {
      field.value = data.smiles;
      editor.close();
    } else if (data.type === 'jsme-close') editor.close();
  });
  editor.onclose = () => {
    el('drawing').src = 'about:blank';
    field.oninput();
  };

  confirm.onclick = () => {
    if (!approved || confirm.disabled) return;
    // A highlighted preview can select the entire route. Insert after it, never replace it.
    const smile = approved;
    const pos = route.value === before ? cursor : route.value.length;
    dialog.close();
    route.setSelectionRange(pos, pos);
    _insertSmilesAtCursor(smile);
    const end = route.selectionEnd;
    _showSmilesPreview(smile, end - smile.length, end);
  };

  document.addEventListener('paste', event => {
    if (editor.open || (!dialog.open && event.target !== route)) return;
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
