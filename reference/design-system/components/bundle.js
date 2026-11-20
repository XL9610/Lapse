/* @ds-bundle: {"format":4,"namespace":"Lapse","components":[{"name":"Icon"},{"name":"Button"},{"name":"Menu"},{"name":"SegmentedControl"},{"name":"WorkflowSteps"},{"name":"PanelSection"},{"name":"SyncBadge"},{"name":"ExifReadout"},{"name":"ParamSlider"},{"name":"Progress"},{"name":"Viewer"},{"name":"FilmStrip"},{"name":"LumaTimeline"},{"name":"FrameTable"},{"name":"LightroomBridge"}]} */
(function () {
  'use strict';
  var React = window.React;
  var h = React.createElement;
  var useState = React.useState, useRef = React.useRef, useMemo = React.useMemo, useEffect = React.useEffect, useLayoutEffect = React.useLayoutEffect, useId = React.useId;

  function cx() { return Array.prototype.filter.call(arguments, Boolean).join(' '); }
  function omit(o, keys) { var r = {}; for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k) && keys.indexOf(k) < 0) r[k] = o[k]; return r; }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function pad(n, w) { var s = String(n); while (s.length < w) s = '0' + s; return s; }
  function signed(v, d) { if (Math.abs(v) < Math.pow(10, -d) / 2) return (0).toFixed(d); return (v > 0 ? '+' : '−') + Math.abs(v).toFixed(d); }
  function clock(sec) { sec = Math.round(sec); return pad(Math.floor(sec / 3600) % 24, 2) + ':' + pad(Math.floor(sec / 60) % 60, 2) + ':' + pad(sec % 60, 2); }
  function thousands(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function typing(e) { var t = e.target; return t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable); }

  function useControlled(value, initial) {
    var s = useState(initial);
    var controlled = value !== undefined && value !== null;
    return [controlled ? value : s[0], function (v) { if (!controlled) s[1](v); }];
  }
  function useWidth(fallback) {
    var ref = useRef(null);
    var s = useState(fallback || 0);
    useLayoutEffect(function () {
      var el = ref.current; if (!el) return undefined;
      s[1](el.clientWidth || fallback || 0);
      if (typeof ResizeObserver === 'undefined') return undefined;
      var ro = new ResizeObserver(function (es) { var w = Math.round(es[0].contentRect.width); if (w > 0) s[1](w); });
      ro.observe(el);
      return function () { ro.disconnect(); };
    }, []);
    return [ref, s[0]];
  }

  /* ---------------- Icons: 16px grid, 1.5px round strokes ---------------- */
  var S = 's', F = 'f', E = 'e';
  var ICONS = {
    play: [[F, 'M5.5 3.6v8.8L12.4 8z']],
    pause: [[S, 'M5.5 3.5v9M10.5 3.5v9']],
    'step-back': [[S, 'M4.5 3.5v9'], [F, 'M12 3.8v8.4L6 8z']],
    'step-fwd': [[S, 'M11.5 3.5v9'], [F, 'M4 3.8v8.4L10 8z']],
    key: [[F, 'M8 2.2l5.8 5.8L8 13.8 2.2 8z']],
    'key-outline': [[S, 'M8 2.8l5.2 5.2L8 13.2 2.8 8z']],
    step: [[F, 'M8 3.5l5 8.5H3z']],
    folder: [[S, 'M2 4.5a1 1 0 0 1 1-1h3l1.5 1.5H13a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z']],
    check: [[S, 'M3.5 8.5l3 3 6-7']],
    done: [[E, 'M8 1.5a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13zM6.9 11.2L4.1 8.4l1.1-1.1 1.7 1.7 4-4 1.1 1.1z']],
    circle: [[S, 'M8 3.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9z']],
    dot: [[F, 'M8 5a3 3 0 1 1 0 6 3 3 0 0 1 0-6z']],
    upload: [[S, 'M8 10V2.8M5 5.6l3-3 3 3M3 10.5v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2']],
    download: [[S, 'M8 2.5v7.2M5 6.8l3 3 3-3M3 10.5v2a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-2']],
    sync: [[S, 'M13 6.5a5 5 0 0 0-9.3-1.4M3 9.5a5 5 0 0 0 9.3 1.4M3.5 2.5v2.8h2.8M12.5 13.5v-2.8H9.7']],
    alert: [[S, 'M8 2.5l6 10.5H2zM8 6.8v2.6'], [F, 'M8 10.6a.8.8 0 1 1 0 1.6.8.8 0 0 1 0-1.6z']],
    info: [[S, 'M8 2.5a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11zM8 7.4v3.4'], [F, 'M8 4.7a.8.8 0 1 1 0 1.6.8.8 0 0 1 0-1.6z']],
    crop: [[S, 'M1.5 4.5h13v7h-13z'], [F, 'M3.5 6.5h2v1h-1v1h-1zM12.5 9.5h-2v-1h1v-1h1z']],
    external: [[S, 'M9.5 2.5h4v4M13.5 2.5L8 8M12 9.5v3a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h3']],
    'chevron-down': [[S, 'M4 6l4 4 4-4']],
    'chevron-right': [[S, 'M6 4l4 4-4 4']],
    'arrow-right': [[S, 'M3 8h10M9.5 4.5L13 8l-3.5 3.5']],
    split: [[S, 'M2.5 3.5h11v9h-11zM8 2v12']],
    image: [[S, 'M2.5 3.5h11v9h-11zM2.5 10.5l3.5-3 3 2.5 2-1.5 2.5 2']],
    table: [[S, 'M2.5 3.5h11v9h-11zM2.5 6.5h11M2.5 9.5h11M6.5 6.5v6']],
    wave: [[S, 'M1.5 8c1.6-3.2 3-3.2 4.4 0s2.8 3.2 4.3 0 2.9-3.2 4.3 0']],
    sunset: [[S, 'M8 2.5V4M3.4 4.9l1 1M12.6 4.9l-1 1M1.8 9.5h1.4M12.8 9.5h1.4M5 9.5a3 3 0 0 1 6 0M2 12.5h12']],
    film: [[S, 'M2.5 3h11v10h-11zM5 3v10M11 3v10M2.5 6H5M2.5 10H5M11 6h2.5M11 10h2.5']],
    wand: [[S, 'M3 13l7.5-7.5M11.5 1.8v2.4M10.3 3h2.4M13.6 5.6v1.6M12.8 6.4h1.6']],
    plus: [[S, 'M8 3v10M3 8h10']],
    minus: [[S, 'M3 8h10']],
    x: [[S, 'M4 4l8 8M12 4l-8 8']],
    eye: [[S, 'M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8zM8 6a2 2 0 1 1 0 4 2 2 0 0 1 0-4z']],
    more: [[F, 'M3.5 6.8a1.2 1.2 0 1 1 0 2.4 1.2 1.2 0 0 1 0-2.4zM8 6.8a1.2 1.2 0 1 1 0 2.4 1.2 1.2 0 0 1 0-2.4zM12.5 6.8a1.2 1.2 0 1 1 0 2.4 1.2 1.2 0 0 1 0-2.4z']],
    zoom: [[S, 'M7 2.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zM10.3 10.3l3.2 3.2']]
  };
  function Icon(p) {
    var size = p.size || 16, parts = ICONS[p.name] || ICONS.circle;
    return h('svg', { className: cx('lp-icon', p.className), width: size, height: size, viewBox: '0 0 16 16', 'aria-hidden': p.title ? undefined : true, role: p.title ? 'img' : undefined, style: p.style },
      p.title ? h('title', null, p.title) : null,
      parts.map(function (pt, i) {
        if (pt[0] === F) return h('path', { key: i, d: pt[1], fill: 'currentColor' });
        if (pt[0] === E) return h('path', { key: i, d: pt[1], fill: 'currentColor', fillRule: 'evenodd' });
        return h('path', { key: i, d: pt[1], fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round' });
      }));
  }
  Icon.names = Object.keys(ICONS);

  /* ---------------- Button ---------------- */
  function Button(p) {
    var rest = omit(p, ['variant', 'size', 'icon', 'iconRight', 'children', 'className', 'pressed']);
    var isz = p.size === 'sm' ? 12 : 14;
    var hasText = p.children != null && p.children !== '' && p.children !== false;
    return h('button', Object.assign({ type: 'button' }, rest, {
      'aria-pressed': p.pressed != null ? !!p.pressed : rest['aria-pressed'],
      className: cx('lp-btn', 'lp-btn--' + (p.variant || 'default'), p.size === 'sm' && 'lp-btn--sm', !hasText && 'lp-btn--icon', p.pressed && 'is-pressed', p.className)
    }),
      p.icon ? h(Icon, { name: p.icon, size: isz }) : null,
      hasText ? h('span', null, p.children) : null,
      p.iconRight ? h(Icon, { name: p.iconRight, size: isz }) : null);
  }

  /* ---------------- Menu ---------------- */
  function Menu(p) {
    var s = useState(!!p.defaultOpen), open = s[0];
    var ref = useRef(null);
    useEffect(function () {
      if (!open) return undefined;
      function onDoc(e) { if (ref.current && !ref.current.contains(e.target)) s[1](false); }
      function onKey(e) { if (e.key === 'Escape') s[1](false); }
      document.addEventListener('pointerdown', onDoc); document.addEventListener('keydown', onKey);
      return function () { document.removeEventListener('pointerdown', onDoc); document.removeEventListener('keydown', onKey); };
    }, [open]);
    var label = p.label || '更多';
    return h('div', { className: cx('lp-menu', p.align === 'left' && 'is-left', p.up && 'is-up', p.className), ref: ref },
      h(Button, { variant: p.variant || 'quiet', size: p.size, icon: p.icon || 'more', iconRight: p.children ? 'chevron-down' : null, 'aria-label': p.children ? undefined : label, title: label, 'aria-haspopup': 'menu', 'aria-expanded': open, onClick: function () { s[1](!open); } }, p.children),
      open ? h('div', { className: 'lp-menu__pop', role: 'menu' }, (p.items || []).map(function (it, i) {
        if (it === '-') return h('div', { key: i, className: 'lp-menu__sep', role: 'separator' });
        return h('button', {
          key: i, type: 'button', role: 'menuitem', disabled: it.disabled, title: it.title,
          className: cx('lp-menu__item', it.tone === 'danger' && 'is-danger'),
          onClick: function () { s[1](false); if (it.onSelect) it.onSelect(); }
        },
          h('span', { className: 'lp-menu__icon' }, it.icon ? h(Icon, { name: it.icon, size: 14 }) : null),
          h('span', { className: 'lp-menu__text' }, h('span', { className: 'lp-menu__label' }, it.label), it.hint ? h('span', { className: cx('lp-menu__hint', it.hintTone === 'attention' && 'is-attention') }, it.hint) : null),
          it.shortcut ? h('kbd', { className: 'lp-menu__kbd' }, it.shortcut) : null);
      })) : null);
  }

  /* ---------------- SegmentedControl ---------------- */
  function SegmentedControl(p) {
    var opts = p.options || [];
    var c = useControlled(p.value, p.defaultValue != null ? p.defaultValue : (opts[0] && opts[0].value));
    return h('div', { className: cx('lp-seg', p.size === 'sm' && 'lp-seg--sm', p.className), role: 'radiogroup', 'aria-label': p.label },
      opts.map(function (o) {
        var on = o.value === c[0];
        return h('button', {
          key: o.value, type: 'button', role: 'radio', 'aria-checked': on, title: o.title,
          'aria-label': o.label ? undefined : o.title,
          className: cx('lp-seg__item', on && 'is-on'),
          onClick: function () { c[1](o.value); if (p.onChange) p.onChange(o.value); }
        }, o.icon ? h(Icon, { name: o.icon, size: 14 }) : null, o.label ? h('span', null, o.label) : null);
      }));
  }

  /* ---------------- WorkflowSteps ---------------- */
  var STEPS = [
    { key: 'import', label: '导入' },
    { key: 'keyframes', label: '关键帧' },
    { key: 'holygrail', label: 'Holy Grail' },
    { key: 'lightroom', label: 'Lightroom 编辑' },
    { key: 'transition', label: '自动过渡' },
    { key: 'deflicker', label: '视觉去闪烁' },
    { key: 'render', label: '渲染' }
  ];
  function WorkflowSteps(p) {
    var steps = p.steps || STEPS;
    var cur = typeof p.current === 'number' ? p.current : steps.findIndex(function (s) { return s.key === p.current; });
    if (cur < 0) cur = 0;
    return h('nav', { className: cx('lp-steps', p.className), 'aria-label': '工作流程' },
      h('ol', null, steps.map(function (s, i) {
        var state = p.done ? (i === cur ? 'current' : p.done.indexOf(s.key) >= 0 ? 'done' : 'todo') : (i < cur ? 'done' : i === cur ? 'current' : 'todo');
        return h('li', { key: s.key, className: 'lp-steps__item is-' + state },
          h('button', {
            type: 'button', className: 'lp-steps__btn', 'aria-current': state === 'current' ? 'step' : undefined,
            'aria-label': s.label + (state === 'done' ? '（已完成）' : ''),
            onClick: p.onSelect ? function () { p.onSelect(s.key, i); } : undefined
          },
            state === 'done' ? h('span', { className: 'lp-steps__done' }, h(Icon, { name: 'done', size: 16 })) : h('span', { className: 'lp-steps__num' }, String(i + 1)),
            h('span', null, s.label)),
          i < steps.length - 1 ? h('span', { className: 'lp-steps__sep', 'aria-hidden': true }) : null);
      })));
  }

  /* ---------------- PanelSection ---------------- */
  function PanelSection(p) {
    var c = useControlled(p.open, p.defaultOpen !== false);
    var open = c[0];
    return h('section', { className: cx('lp-sec', !open && 'is-closed', p.className) },
      h('header', { className: 'lp-sec__head' },
        h('button', {
          type: 'button', className: 'lp-sec__toggle', 'aria-expanded': open,
          onClick: function () { c[1](!open); if (p.onToggle) p.onToggle(!open); }
        }, h(Icon, { name: open ? 'chevron-down' : 'chevron-right', size: 12 }), h('span', null, p.title)),
        p.meta != null ? h('span', { className: cx('lp-sec__meta', p.metaTone === 'attention' && 'is-attention') }, p.meta) : null,
        p.actions ? h('span', { className: 'lp-sec__actions' }, p.actions) : null),
      open ? h('div', { className: cx('lp-sec__body', p.flush && 'is-flush') }, p.children) : null);
  }

  /* ---------------- SyncBadge ---------------- */
  var SYNC = {
    unwritten: { label: '未写入', icon: 'circle' },
    written: { label: '已写入 XMP', icon: 'upload' },
    synced: { label: '已同步', icon: 'check' },
    modified: { label: 'LR 有改动', icon: 'download' },
    conflict: { label: '冲突', icon: 'alert' }
  };
  function syncLabel(state, count) {
    if (state === 'modified' && count) return count + ' 个关键帧有改动';
    if (state === 'conflict' && count) return count + ' 个关键帧冲突';
    return SYNC[state].label;
  }
  function SyncBadge(p) {
    var state = SYNC[p.state] ? p.state : 'unwritten', s = SYNC[state], label = p.label || syncLabel(state, p.count);
    var cls = cx('lp-sync', 'lp-sync--' + state, p.compact && 'lp-sync--compact', p.onClick && 'is-button', p.className);
    if (p.compact) return h('span', { className: cls, title: label, role: 'img', 'aria-label': label }, h(Icon, { name: s.icon, size: 12 }));
    var kids = [h(Icon, { key: 'i', name: s.icon, size: 12 }), h('span', { key: 'l' }, label)];
    if (p.onClick && p.action) kids.push(h('span', { key: 'a', className: 'lp-sync__action' }, p.action));
    if (p.onClick) return h('button', { type: 'button', className: cls, onClick: p.onClick, title: p.title }, kids);
    return h('span', { className: cls, title: p.title }, kids);
  }

  /* ---------------- ExifReadout ---------------- */
  var EXIF_LABEL = { shutter: '快门', iso: 'ISO', aperture: '光圈', ev: '曝光', lum: '亮度', time: '时间' };
  function ExifReadout(p) {
    var changed = p.changed || [], stack = p.layout === 'stack';
    var items = [
      p.shutter != null && { k: 'shutter', v: p.shutter + ' s' },
      p.iso != null && { k: 'iso', v: stack ? String(p.iso) : 'ISO ' + p.iso },
      p.aperture != null && { k: 'aperture', v: 'f/' + p.aperture },
      p.ev != null && { k: 'ev', v: signed(p.ev, 2) + ' EV' },
      p.lum != null && { k: 'lum', v: p.lum.toFixed(1) + ' %' },
      p.time && { k: 'time', v: p.time }
    ].filter(Boolean);
    return h('dl', { className: cx('lp-exif', stack && 'lp-exif--stack', p.overlay && 'lp-exif--overlay', p.className), 'data-theme': p.overlay ? 'dark' : undefined },
      items.map(function (it) {
        var ch = changed.indexOf(it.k) >= 0;
        return h('div', { key: it.k, className: cx('lp-exif__item', 'lp-exif__item--' + it.k, ch && 'is-changed') },
          h('dt', null, EXIF_LABEL[it.k]),
          h('dd', null, ch ? h(Icon, { name: 'step', size: 10 }) : null, it.v, ch ? h('span', { className: 'lp-sr' }, '（相对上一帧有变化）') : null));
      }));
  }

  /* ---------------- ParamSlider ---------------- */
  var KEY_HINT = { key: '此参数在这一帧有关键帧 · 点击移除', interp: '此参数有动画，这一帧是插值 · 点击在此帧打关键帧', none: '此参数没有动画 · 点击在此帧打关键帧' };
  function ParamSlider(p) {
    var min = p.min != null ? p.min : -100, max = p.max != null ? p.max : 100, step = p.step || 1;
    var dec = p.decimals != null ? p.decimals : (String(step).split('.')[1] || '').length;
    var c = useControlled(p.value, p.defaultValue != null ? p.defaultValue : (min < 0 && max > 0 ? 0 : min));
    var v = c[0];
    var bip = p.bipolar != null ? p.bipolar : (min < 0 && max > 0);
    function pctOf(x) { return clamp((x - min) / (max - min) * 100, 0, 100); }
    var pct = pctOf(v), zero = bip ? pctOf(0) : 0;
    var ks = p.keyState || 'none';
    var id = useId();
    function fmt(x) { return p.format ? p.format(x) : (bip ? signed(x, dec) : x.toFixed(dec)) + (p.unit ? ' ' + p.unit : ''); }
    function set(nv) { c[1](nv); if (p.onChange) p.onChange(nv); }
    var hasPending = p.pending != null && Math.abs(p.pending - v) > step / 2;
    var showKey = !p.readOnly && (p.onKeyToggle || ks !== 'none');
    var valueEl = hasPending
      ? h('span', { className: 'lp-param__diff', title: 'Lightroom 中的新值，读取后生效' },
          h('span', { className: 'lp-param__old' }, fmt(v)), h(Icon, { name: 'arrow-right', size: 10 }), h('span', { className: 'lp-param__new' }, fmt(p.pending)))
      : h('output', { htmlFor: p.readOnly ? undefined : id, className: 'lp-param__value' }, fmt(v));
    return h('div', { className: cx('lp-param', p.readOnly && 'is-readonly', p.disabled && 'is-disabled', hasPending && 'is-pending', p.changed && 'is-changed', p.className) },
      h('div', { className: 'lp-param__top' },
        p.readOnly ? h('span', { className: 'lp-param__label', id: id }, p.label) : h('label', { htmlFor: id, className: 'lp-param__label' }, p.label),
        p.changed ? h('span', { className: 'lp-param__updated' }, '已更新') : null,
        valueEl,
        showKey ? h('button', {
          type: 'button', className: 'lp-param__key is-' + ks, title: KEY_HINT[ks], 'aria-label': p.label + '：' + KEY_HINT[ks],
          'aria-pressed': ks === 'key', disabled: p.disabled, onClick: p.onKeyToggle
        }, h(Icon, { name: ks === 'key' ? 'key' : 'key-outline', size: 12 })) : null),
      h('div', { className: 'lp-param__track' },
        h('span', { className: cx('lp-param__rail', p.track === 'temp' && 'is-temp', p.track === 'tint' && 'is-tint') }),
        bip ? h('span', { className: 'lp-param__zero', style: { left: zero + '%' } }) : null,
        h('span', { className: 'lp-param__fill', style: { left: Math.min(pct, zero) + '%', width: Math.abs(pct - zero) + '%' } }),
        hasPending ? h('span', { className: 'lp-param__ghost', style: { left: pctOf(p.pending) + '%' } }) : null,
        p.readOnly ? h('span', { className: 'lp-param__tick', style: { left: pct + '%' } }) : h('input', {
          id: id, type: 'range', min: min, max: max, step: step, value: v, disabled: p.disabled,
          onChange: function (e) { set(parseFloat(e.target.value)); },
          onDoubleClick: function () { set(p.resetValue != null ? p.resetValue : (bip ? 0 : min)); }
        }),
        p.readOnly ? null : h('span', { className: 'lp-param__thumb', style: { left: pct + '%' } })));
  }

  /* ---------------- Progress ---------------- */
  function Progress(p) {
    var v = clamp(p.value || 0, 0, 1), pctTxt = Math.round(v * 100) + '%';
    return h('div', { className: cx('lp-prog', p.inline && 'lp-prog--inline', p.className) },
      (p.label || p.detail != null) ? h('div', { className: 'lp-prog__head' },
        h('span', { className: 'lp-prog__label' }, p.label),
        p.inline ? null : h('span', { className: 'lp-prog__detail' }, p.detail != null ? p.detail : pctTxt)) : null,
      h('div', { className: 'lp-prog__track', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(v * 100), 'aria-label': p.label },
        h('span', { className: 'lp-prog__fill', style: { width: v * 100 + '%' } })),
      p.inline ? h('span', { className: 'lp-prog__detail' }, p.detail != null ? p.detail : pctTxt) : null);
  }

  /* ---------------- Demo sequence: a day-to-night "holy grail" timelapse ---------------- */
  function rng(seed) { var a = seed | 0; return function () { a = a + 0x6D2B79F5 | 0; var t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function sig(x) { return 1 / (1 + Math.exp(-x)); }
  function ramp(t, mid, k) { var a = sig(-mid * k), b = sig((1 - mid) * k); return (sig((t - mid) * k) - a) / (b - a); }
  var SHUTTERS = ['1/500', '1/250', '1/125', '1/60', '1/30', '1/15', '1/8', '1/4', '1/2', '1', '2'];
  var ISOS = [100, 200, 400, 800, 1600, 3200];
  var seqCache = {};
  function demoSequence(n, opts) {
    n = n || 1248; opts = opts || {};
    var cacheKey = n + ':' + (opts.seed || 7);
    if (seqCache[cacheKey]) return seqCache[cacheKey];
    var rand = rng(opts.seed || 7), start = opts.start != null ? opts.start : (16 * 3600 + 48 * 60), interval = opts.interval || 4;
    var frames = [], steps = [], cam = 0;
    for (var i = 0; i < n; i++) {
      var t = n > 1 ? i / (n - 1) : 0;
      var scene = -13 * ramp(t, 0.5, 7);
      var desired = 0.35 - 1.7 * ramp(t, 0.55, 6);
      var changed = [];
      if (scene + cam < desired - 0.5 && cam < 16) {
        cam += 1;
        changed.push(cam <= SHUTTERS.length - 1 ? 'shutter' : 'iso');
        steps.push({ frame: i, from: frames[i - 1] ? (changed[0] === 'shutter' ? frames[i - 1].shutter : 'ISO ' + frames[i - 1].iso) : '', to: '' });
      }
      var noise = (rand() - 0.5) * 0.08 + 0.025 * Math.sin(i * 0.9);
      var stops = scene + cam + noise;
      var si = Math.min(cam, SHUTTERS.length - 1), ii = Math.max(0, cam - (SHUTTERS.length - 1));
      var f = {
        frame: i, file: 'DSC' + pad(4210 + i, 5) + '.ARW', time: clock(start + i * interval), t: t,
        shutter: SHUTTERS[si], iso: ISOS[Math.min(ii, ISOS.length - 1)], aperture: 4,
        lum: clamp(48 + 21 * stops, 2, 98), smooth: 48 + 21 * desired, hg: -cam, changed: changed
      };
      f.ev = Math.round((f.smooth - f.lum) / 21 * 100) / 100;
      if (changed.length) steps[steps.length - 1].to = changed[0] === 'shutter' ? f.shutter : 'ISO ' + f.iso;
      frames.push(f);
    }
    var keyframes = [0, 140, 296, 420, 552, 700, 820, 958, 1104, 1247].map(function (k) { return Math.round(k / 1247 * (n - 1)); });
    var out = { n: n, frames: frames, steps: steps, keyframes: keyframes, start: start, interval: interval };
    seqCache[cacheKey] = out;
    return out;
  }
  function filmRange(current, count, step, n) {
    var mid = (count - 1) / 2;
    return [clamp(current - mid * step, 0, n - 1), clamp(current + mid * step, 0, n - 1)];
  }

  /* ---------------- Scene: a procedural placeholder photo (sunset over the sea) ---------------- */
  var SKY = [
    [0.00, [70, 124, 186], [176, 203, 228]],
    [0.26, [82, 112, 168], [232, 190, 132]],
    [0.40, [62, 74, 128], [240, 140, 84]],
    [0.52, [40, 46, 96], [198, 102, 92]],
    [0.64, [22, 28, 64], [92, 80, 122]],
    [0.80, [10, 14, 34], [34, 38, 70]],
    [1.00, [5, 7, 18], [15, 19, 38]]
  ];
  function mix(a, b, t) { return [0, 1, 2].map(function (i) { return Math.round(a[i] + (b[i] - a[i]) * t); }); }
  function rgb(c, k) { k = k == null ? 1 : k; return 'rgb(' + Math.round(c[0] * k) + ',' + Math.round(c[1] * k) + ',' + Math.round(c[2] * k) + ')'; }
  function skyAt(t) {
    t = clamp(t, 0, 1);
    for (var i = 0; i < SKY.length - 1; i++) {
      if (t <= SKY[i + 1][0]) { var u = (t - SKY[i][0]) / (SKY[i + 1][0] - SKY[i][0]); return { top: mix(SKY[i][1], SKY[i + 1][1], u), hor: mix(SKY[i][2], SKY[i + 1][2], u) }; }
    }
    return { top: SKY[SKY.length - 1][1], hor: SKY[SKY.length - 1][2] };
  }
  var STARS = (function () { var r = rng(3), s = []; for (var i = 0; i < 70; i++) s.push([r() * 1600, r() * 560, 0.6 + r() * 1.6, 0.35 + r() * 0.65]); return s; })();
  var LIGHTS = (function () { var r = rng(11), s = []; for (var i = 0; i < 36; i++) s.push([560 + r() * 760, 606 + r() * 6, 1 + r() * 1.6]); return s; })();
  function Scene(p) {
    var uid = useId().replace(/:/g, '');
    var t = p.t || 0, sk = skyAt(t);
    var sun = clamp(1 - t / 0.44, 0, 1), glow = clamp(1 - Math.abs(t - 0.38) / 0.3, 0, 1), night = clamp((t - 0.6) / 0.3, 0, 1);
    var sunY = 330 + t * 700;
    var land = rgb(mix(sk.top, [8, 9, 14], 0.72));
    var far = rgb(mix(mix(sk.top, sk.hor, 0.55), [10, 12, 20], 0.45));
    var detailed = !p.thumb;
    return h('svg', { viewBox: '0 0 1600 1067', preserveAspectRatio: 'xMidYMid slice', 'aria-hidden': true },
      h('defs', null,
        h('linearGradient', { id: uid + 's', x1: 0, y1: 0, x2: 0, y2: 1 },
          h('stop', { offset: 0, stopColor: rgb(sk.top) }), h('stop', { offset: 0.58, stopColor: rgb(sk.hor) })),
        h('linearGradient', { id: uid + 'w', x1: 0, y1: 0, x2: 0, y2: 1 },
          h('stop', { offset: 0, stopColor: rgb(sk.hor, 0.62) }), h('stop', { offset: 1, stopColor: rgb(sk.top, 0.35) })),
        h('radialGradient', { id: uid + 'g', cx: 0.64, cy: 0.58, r: 0.42 },
          h('stop', { offset: 0, stopColor: 'rgb(255,196,120)', stopOpacity: 0.75 * glow }), h('stop', { offset: 1, stopColor: 'rgb(255,160,90)', stopOpacity: 0 }))),
      h('rect', { width: 1600, height: 1067, fill: 'url(#' + uid + 's)' }),
      h('rect', { width: 1600, height: 1067, fill: 'url(#' + uid + 'g)' }),
      detailed && night > 0 ? h('g', { opacity: night }, STARS.map(function (s, i) { return h('circle', { key: i, cx: s[0], cy: s[1], r: s[2], fill: '#e8ecff', opacity: s[3] }); })) : null,
      sun > 0 ? h('circle', { cx: 1030, cy: sunY, r: 30, fill: 'rgb(255,232,186)', opacity: Math.min(1, sun * 1.4) }) : null,
      h('path', { d: 'M560 612 L820 468 Q880 440 940 468 L1220 612 Z', fill: far }),
      h('rect', { y: 612, width: 1600, height: 455, fill: 'url(#' + uid + 'w)' }),
      sun > 0 ? h('ellipse', { cx: 1030, cy: 700, rx: 18 + 30 * sun, ry: 90, fill: 'rgb(255,214,150)', opacity: 0.22 * sun }) : null,
      detailed && night > 0 ? h('g', { opacity: night }, LIGHTS.map(function (l, i) { return h('circle', { key: i, cx: l[0], cy: l[1], r: l[2], fill: '#ffd38a' }); })) : null,
      h('path', { d: 'M120 650 Q210 540 330 566 Q420 548 470 650 Z', fill: land }),
      h('path', { d: 'M318 566 v-58 h6 v58', fill: land }),
      detailed && night > 0.3 ? h('circle', { cx: 321, cy: 506, r: 4, fill: '#fff1c8', opacity: night }) : null,
      h('path', { d: 'M0 1067 V880 Q140 830 300 860 Q480 900 640 960 Q760 1010 860 1067 Z', fill: rgb(mix(sk.top, [4, 5, 8], 0.85)) }));
  }

  /* ---------------- Viewer ---------------- */
  function Viewer(p) {
    var mode = useControlled(p.mode, p.defaultMode || 'preview');
    var info = useControlled(p.info, !!p.defaultInfo);
    var crop = useControlled(p.crop, !!p.defaultCrop);
    var seq = p.data || demoSequence();
    var frame = p.frame != null ? p.frame : 700;
    var f = seq.frames[clamp(frame, 0, seq.n - 1)];
    var t = p.t != null ? p.t : f.t;
    var isKey = seq.keyframes.indexOf(frame) >= 0, keyNo = seq.keyframes.indexOf(frame) + 1;
    var srcAspect = p.sourceAspect || 1.5, outAspect = p.outputAspect || 16 / 9;
    var band = Math.min(1, srcAspect / outAspect), cut = (1 - band) / 2 * 100;
    function setMode(m) { mode[1](m); if (p.onModeChange) p.onModeChange(m); }
    function toggleInfo() { var nv = !info[0]; info[1](nv); if (p.onInfoChange) p.onInfoChange(nv); }
    function toggleCrop() { var nv = !crop[0]; crop[1](nv); if (p.onCropChange) p.onCropChange(nv); }
    var infoRef = useRef(toggleInfo); infoRef.current = toggleInfo;
    useEffect(function () {
      if (p.hotkeys === false) return undefined;
      function onKey(e) { if (!typing(e) && !e.metaKey && !e.ctrlKey && (e.key === 'i' || e.key === 'I')) infoRef.current(); }
      document.addEventListener('keydown', onKey);
      return function () { document.removeEventListener('keydown', onKey); };
    }, [p.hotkeys]);
    var m = mode[0];
    return h('div', { className: cx('lp-viewer', p.className), style: p.style },
      p.toolbar === false ? null : h('div', { className: 'lp-viewer__bar' },
        h(SegmentedControl, { size: 'sm', label: '预览模式', value: m, onChange: setMode, options: [
          { value: 'original', label: '原片', icon: 'image' }, { value: 'preview', label: '预览', icon: 'eye' }, { value: 'split', label: '对比', icon: 'split' }] }),
        h('span', { className: 'lp-spacer' }),
        h('span', { className: 'lp-viewer__transport' },
          h(Button, { variant: 'quiet', size: 'sm', icon: 'step-back', title: '上一帧', 'aria-label': '上一帧', onClick: p.onPrev }),
          h(Button, { variant: 'quiet', size: 'sm', icon: p.playing ? 'pause' : 'play', title: p.playing ? '暂停' : '播放预览', 'aria-label': p.playing ? '暂停' : '播放预览', onClick: p.onPlay }),
          h(Button, { variant: 'quiet', size: 'sm', icon: 'step-fwd', title: '下一帧', 'aria-label': '下一帧', onClick: p.onNext })),
        h('span', { className: 'lp-viewer__fps' }, (p.fps || 25) + ' fps'),
        h('span', { className: 'lp-spacer' }),
        h(Button, { variant: 'quiet', size: 'sm', icon: 'crop', pressed: crop[0], onClick: toggleCrop, title: '显示 16:9 输出裁切线' }, '16:9'),
        h(Button, { variant: 'quiet', size: 'sm', icon: 'info', pressed: info[0], onClick: toggleInfo, title: '在画面上显示帧号和拍摄参数（I）' }, '信息'),
        h(Button, { variant: 'quiet', size: 'sm', icon: 'zoom', iconRight: 'chevron-down' }, '适合')),
      h('div', { className: 'lp-viewer__stage' },
        h('div', { className: 'lp-viewer__img', style: { aspectRatio: String(srcAspect) } },
          m === 'original' ? h('div', { className: 'lp-viewer__layer is-original' }, h(Scene, { t: t })) : null,
          m === 'preview' ? h('div', { className: 'lp-viewer__layer' }, h(Scene, { t: t })) : null,
          m === 'split' ? h(React.Fragment, null,
            h('div', { className: 'lp-viewer__layer' }, h(Scene, { t: t })),
            h('div', { className: 'lp-viewer__layer is-original', style: { clipPath: 'inset(0 50% 0 0)' } }, h(Scene, { t: t })),
            h('div', { className: 'lp-viewer__split' })) : null,
          crop[0] && cut > 0 ? h('div', { className: 'lp-viewer__crop', 'data-theme': 'dark' },
            h('div', { className: 'lp-viewer__mask', style: { top: 0, height: cut + '%' } }),
            h('div', { className: 'lp-viewer__mask', style: { bottom: 0, height: cut + '%' } }),
            h('div', { className: 'lp-viewer__band', style: { top: cut + '%', bottom: cut + '%' } }),
            h('span', { className: 'lp-chip lp-viewer__croplabel', style: { top: 'calc(' + cut + '% + 8px)' } }, '16:9 输出 · 上下各裁 ' + cut.toFixed(1) + '%')) : null,
          info[0] ? h('div', { className: 'lp-viewer__tl', 'data-theme': 'dark' },
            h('span', { className: 'lp-chip lp-chip--time' }, h('b', null, pad(frame + 1, 4)), h('span', null, ' / ' + pad(seq.n, 4))),
            isKey ? h('span', { className: 'lp-chip' }, h(Icon, { name: 'key', size: 12 }), '关键帧 ' + keyNo) : null) : null,
          m === 'split' ? h('div', { className: 'lp-viewer__tr', 'data-theme': 'dark' }, h('span', { className: 'lp-chip' }, '原片  |  预览')) : null,
          info[0] ? h('div', { className: 'lp-viewer__bl' },
            h(ExifReadout, { overlay: true, shutter: f.shutter, iso: f.iso, aperture: f.aperture, ev: p.ev != null ? p.ev : f.ev + (p.exposureOffset || 0), time: f.time, changed: f.changed })) : null)));
  }

  /* ---------------- FilmStrip ---------------- */
  function FilmStrip(p) {
    var seq = p.data || demoSequence();
    var w = useWidth(800), ref = w[0], width = w[1];
    var count = p.count || clamp(Math.floor((width - 16) / 82), 3, 41);
    if (count % 2 === 0) count -= 1;
    var cur = clamp(p.current != null ? p.current : 700, 0, seq.n - 1), step = p.step || 12, mid = (count - 1) / 2;
    var attention = p.attention || [];
    var thumbs = [];
    for (var i = 0; i < count; i++) {
      var fr = cur + (i - mid) * step, isKey = false;
      if (i !== mid) {
        for (var k = 0; k < seq.keyframes.length; k++) if (Math.abs(seq.keyframes[k] - fr) <= step / 2) { fr = seq.keyframes[k]; isKey = true; break; }
      } else isKey = seq.keyframes.indexOf(cur) >= 0;
      thumbs.push({ i: i, frame: fr, key: isKey, cur: i === mid, out: fr < 0 || fr > seq.n - 1 });
    }
    return h('div', { ref: ref, className: cx('lp-strip', p.className), role: 'listbox', 'aria-label': '胶片条 · 每 ' + step + ' 帧一张' },
      thumbs.map(function (tb) {
        if (tb.out) return h('span', { key: tb.i, className: 'lp-strip__thumb is-empty', 'aria-hidden': true });
        var f = seq.frames[tb.frame], att = tb.key && attention.indexOf(tb.frame) >= 0;
        return h('button', {
          key: tb.i, type: 'button', role: 'option', 'aria-selected': tb.cur,
          className: cx('lp-strip__thumb', tb.key && 'is-key', att && 'is-attention', tb.cur && 'is-current'),
          title: '第 ' + (tb.frame + 1) + ' 帧 · ' + f.time + (tb.key ? ' · 关键帧' : '') + (att ? '（Lightroom 有改动）' : ''),
          onClick: function () { if (p.onSelect) p.onSelect(tb.frame); }
        }, h(Scene, { t: f.t, thumb: true }),
          tb.key ? h('span', { className: 'lp-strip__key', 'data-theme': 'dark' }, h(Icon, { name: 'key', size: 10 })) : null,
          h('span', { className: 'lp-strip__num', 'data-theme': 'dark' }, pad(tb.frame + 1, 4)));
      }));
  }

  /* ---------------- LumaTimeline ---------------- */
  function LumaTimeline(p) {
    var seq = p.data || demoSequence();
    var n = seq.n, frames = seq.frames;
    var w = useWidth(900), ref = w[0], W = Math.max(320, w[1]);
    var H = p.height || 160;
    var ph = useControlled(p.playhead, p.defaultPlayhead != null ? p.defaultPlayhead : 700);
    var head = ph[0];
    var attention = p.attention || [];
    var dragging = useRef(false);
    var L = 48, R = 14, KEY_T = 4, KEY_H = 18, PLOT_T = KEY_T + KEY_H + 6, STEP_H = 12, AX = 16, AVG_H = 6;
    var plotB = H - AX - AVG_H - STEP_H - 8;
    var PW = W - L - R;
    function X(i) { return L + (n > 1 ? i / (n - 1) : 0) * PW; }
    function Y(v) { return PLOT_T + (1 - v / 100) * (plotB - PLOT_T); }
    var paths = useMemo(function () {
      var raw = '', sm = '';
      for (var i = 0; i < n; i++) {
        raw += (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(frames[i].lum).toFixed(1);
        if (i % 3 === 0 || i === n - 1) sm += (sm ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(frames[i].smooth).toFixed(1);
      }
      return { raw: raw, sm: sm };
    }, [seq, W, H]);
    var ticks = [];
    var firstMin = Math.ceil(seq.start / 600) * 600;
    for (var s = firstMin; s <= seq.start + (n - 1) * seq.interval; s += 600) ticks.push({ i: (s - seq.start) / seq.interval, label: clock(s).slice(0, 5) });
    var avgStops = [];
    for (var q = 0; q <= 10; q++) { var sk = skyAt(q / 10); avgStops.push(h('stop', { key: q, offset: q / 10, stopColor: rgb(mix(sk.top, sk.hor, 0.5)) })); }
    var uid = useId().replace(/:/g, '');
    var selKey = p.selectedKey != null ? p.selectedKey : (seq.keyframes.indexOf(head) >= 0 ? head : null);
    function seekFromEvent(e) {
      var r = e.currentTarget.getBoundingClientRect();
      var x = (e.clientX - r.left) * (W / r.width);
      var i = clamp(Math.round((x - L) / PW * (n - 1)), 0, n - 1);
      if (p.snap !== false) { for (var k = 0; k < seq.keyframes.length; k++) if (Math.abs(X(seq.keyframes[k]) - X(i)) < 5) i = seq.keyframes[k]; }
      ph[1](i); if (p.onSeek) p.onSeek(i);
    }
    var flagW = 34, flagX = clamp(X(head) - flagW / 2, L - 4, W - R - flagW + 4);
    var range = p.range;
    var avgY = H - AX - AVG_H;
    return h('div', { className: cx('lp-tl', p.className), style: p.style },
      p.header === false ? null : h('div', { className: 'lp-tl__head' },
        h('span', { className: 'lp-tl__title' }, p.title || '亮度'),
        h('ul', { className: 'lp-tl__legend' },
          h('li', null, h('i', { className: 'lp-tl__sw lp-tl__sw--raw' }), '原片亮度'),
          h('li', null, h('i', { className: cx('lp-tl__sw lp-tl__sw--smooth', p.estimate && 'is-dashed') }), p.estimate ? '去闪烁目标（预估）' : '去闪烁目标'),
          h('li', { className: 'is-key' }, h(Icon, { name: 'key', size: 10 }), '关键帧 ' + seq.keyframes.length),
          attention.length ? h('li', { className: 'is-attention' }, h(Icon, { name: 'key', size: 10 }), attention.length + ' 个有改动') : null,
          h('li', { className: 'is-step' }, h(Icon, { name: 'step', size: 10 }), '曝光变化 ' + seq.steps.length)),
        p.meta ? h('span', { className: 'lp-tl__meta' }, p.meta) : null),
      h('div', { className: 'lp-tl__plot', ref: ref, style: { height: H } },
        h('svg', {
          viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, role: 'slider', tabIndex: 0,
          'aria-label': '时间线播放头', 'aria-valuemin': 1, 'aria-valuemax': n, 'aria-valuenow': head + 1,
          'aria-valuetext': '第 ' + (head + 1) + ' 帧，' + frames[head].time,
          onPointerDown: function (e) { dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId); seekFromEvent(e); },
          onPointerMove: function (e) { if (dragging.current) seekFromEvent(e); },
          onPointerUp: function () { dragging.current = false; },
          onKeyDown: function (e) {
            var d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
            if (e.shiftKey) d *= 10;
            if (d) { e.preventDefault(); var i = clamp(head + d, 0, n - 1); ph[1](i); if (p.onSeek) p.onSeek(i); }
          }
        },
          h('defs', null, h('linearGradient', { id: uid + 'avg' }, avgStops)),
          h('rect', { className: 'g-lane', x: L, y: KEY_T, width: PW, height: KEY_H, rx: 2 }),
          h('text', { className: 'g-lanelabel', x: L - 6, y: KEY_T + 13, textAnchor: 'end' }, '关键帧'),
          range ? h('rect', { className: 'g-range', x: X(range[0]), y: PLOT_T, width: Math.max(2, X(range[1]) - X(range[0])), height: plotB - PLOT_T }) : null,
          [0, 25, 50, 75, 100].map(function (v) { return h('line', { key: 'g' + v, className: 'g-grid', x1: L, x2: W - R, y1: Y(v), y2: Y(v) }); }),
          ticks.map(function (tk) { return h('line', { key: 'v' + tk.i, className: 'g-grid', x1: X(tk.i), x2: X(tk.i), y1: PLOT_T, y2: plotB }); }),
          [0, 50, 100].map(function (v) { return h('text', { key: 'y' + v, className: 'g-axis', x: L - 6, y: Y(v) + 4, textAnchor: 'end' }, v + '%'); }),
          seq.keyframes.map(function (k) { return h('line', { key: 'kl' + k, className: cx('g-keyline', attention.indexOf(k) >= 0 && 'is-attention'), x1: X(k), x2: X(k), y1: KEY_T + KEY_H, y2: plotB }); }),
          h('path', { className: 'g-raw', d: paths.raw }),
          h('path', { className: cx('g-smooth', p.estimate && 'is-dashed'), d: paths.sm }),
          range ? h('g', { className: 'g-bracket' },
            h('path', { d: 'M' + X(range[0]) + ' ' + (PLOT_T + 6) + 'V' + PLOT_T + 'H' + X(range[1]) + 'V' + (PLOT_T + 6) }),
            h('text', { x: X(range[0]) + 4, y: PLOT_T + 13, textAnchor: 'start' }, p.rangeLabel || '胶片条')) : null,
          seq.keyframes.map(function (k, idx) {
            var cxp = X(k), cy = KEY_T + KEY_H / 2, r = k === selKey ? 6.5 : 5, att = attention.indexOf(k) >= 0;
            return h('path', { key: 'k' + k, className: cx('g-key', att && 'is-attention', k === selKey && 'is-sel'), d: 'M' + cxp + ' ' + (cy - r) + 'L' + (cxp + r) + ' ' + cy + 'L' + cxp + ' ' + (cy + r) + 'L' + (cxp - r) + ' ' + cy + 'Z' },
              h('title', null, '关键帧 ' + (idx + 1) + ' · 第 ' + (k + 1) + ' 帧 · ' + frames[k].time + (att ? ' · Lightroom 有改动' : '')));
          }),
          seq.steps.map(function (st) {
            var x = X(st.frame), y = plotB + 4;
            return h('path', { key: 's' + st.frame, className: 'g-step', d: 'M' + x + ' ' + y + 'L' + (x + 4) + ' ' + (y + 7) + 'L' + (x - 4) + ' ' + (y + 7) + 'Z' },
              h('title', null, '曝光变化 · ' + frames[st.frame].time + ' · ' + st.from + ' → ' + st.to));
          }),
          h('rect', { x: L, y: avgY, width: PW, height: AVG_H, fill: 'url(#' + uid + 'avg)', rx: 1 },
            h('title', null, '画面平均色：每一帧的平均颜色，用来快速找到日落和入夜的位置')),
          h('text', { className: 'g-lanelabel', x: L - 6, y: avgY + 6, textAnchor: 'end' }, '平均色'),
          ticks.map(function (tk) { return h('text', { key: 't' + tk.i, className: 'g-axis', x: X(tk.i), y: H - 3, textAnchor: 'middle' }, tk.label); }),
          h('line', { className: 'g-ph', x1: X(head), x2: X(head), y1: KEY_T, y2: H - AX }),
          h('rect', { className: 'g-flag', x: flagX, y: 0, width: flagW, height: 13, rx: 2 }),
          h('text', { className: 'g-flagtext', x: flagX + flagW / 2, y: 10, textAnchor: 'middle' }, pad(head + 1, 4)))));
  }

  /* ---------------- FrameTable ---------------- */
  function FrameTable(p) {
    var seq = p.data || demoSequence();
    var from = p.from != null ? p.from : 694, count = p.count || 14;
    var sel = useControlled(p.selected, p.defaultSelected != null ? p.defaultSelected : 700);
    var rows = p.rows || seq.frames.slice(from, from + count);
    var cols = [
      ['#', 'is-num'], ['文件', ''], ['时间', 'is-tab'], ['快门', 'is-num'], ['ISO', 'is-num'], ['光圈', 'is-num'], ['亮度', 'is-tab is-right'], ['曝光', 'is-tab is-right'], ['关键帧', 'is-center'], ['XMP', 'is-center']
    ];
    var QUIET = { synced: 1, written: 1 };
    return h('div', { className: cx('lp-table-wrap', p.className), style: { maxHeight: p.height } },
      h('table', { className: 'lp-table' },
        h('thead', null, h('tr', null, cols.map(function (c) { return h('th', { key: c[0], className: c[1], scope: 'col' }, c[0]); }))),
        h('tbody', null, rows.map(function (f) {
          var isKey = seq.keyframes.indexOf(f.frame) >= 0, isSel = f.frame === sel[0], chg = f.changed || [];
          var ev = f.ev + (p.exposureOffset || 0);
          var sync = p.syncOf ? p.syncOf(f) : 'written';
          return h('tr', {
            key: f.frame, className: cx(isSel && 'is-sel', isKey && 'is-key'), 'aria-selected': isSel,
            onClick: function () { sel[1](f.frame); if (p.onSelect) p.onSelect(f.frame); }
          },
            h('td', { className: 'is-num' }, pad(f.frame + 1, 4)),
            h('td', { className: 'is-dim' }, f.file),
            h('td', { className: 'is-tab' }, f.time),
            h('td', { className: cx('is-num', chg.indexOf('shutter') >= 0 && 'is-changed') }, h('span', { className: 'lp-cell' }, chg.indexOf('shutter') >= 0 ? h(Icon, { name: 'step', size: 9, title: '快门变化' }) : null, f.shutter)),
            h('td', { className: cx('is-num', chg.indexOf('iso') >= 0 && 'is-changed') }, h('span', { className: 'lp-cell' }, chg.indexOf('iso') >= 0 ? h(Icon, { name: 'step', size: 9, title: 'ISO 变化' }) : null, f.iso)),
            h('td', { className: 'is-num is-dim' }, 'f/' + f.aperture),
            h('td', { className: 'is-tab is-right' }, h('span', { className: 'lp-lumbar' }, f.lum.toFixed(1), h('i', null, h('b', { style: { width: f.lum + '%' } })))),
            h('td', { className: 'is-tab is-right' }, signed(ev, 2)),
            h('td', { className: 'is-center lp-col-key' }, isKey ? h('span', { className: 'lp-cell-center' }, h(Icon, { name: 'key', size: 11, title: '关键帧' })) : null),
            h('td', { className: 'is-center' }, QUIET[sync] ? null : h('span', { className: 'lp-cell-center' }, h(SyncBadge, { compact: true, state: sync }))));
        }))));
  }

  /* ---------------- LightroomBridge ---------------- */
  var LR_STEPS = [
    ['写入 XMP', '把关键帧和 Holy Grail 曝光补偿写进每张 RAW 的 .xmp'],
    ['在 Lightroom 中读取元数据', '选中文件夹 → 元数据 → 从文件读取元数据'],
    ['只修关键帧', '按 ★★★★ 过滤，只调整 Lapse 标出的关键帧'],
    ['存回文件', '全选 → 元数据 → 将元数据存储到文件（⌘S）'],
    ['回到 Lapse 读取改动', '读取后才能做自动过渡']
  ];
  function LightroomBridge(p) {
    var state = p.state || 'modified', count = p.count != null ? p.count : 3;
    var full = useState(!!p.defaultExpanded);
    var cur = state === 'unwritten' ? 0 : state === 'written' ? 1 : state === 'synced' ? 5 : 4;
    var NOW = {
      unwritten: ['先写入 XMP', 'Lightroom 只认 .xmp 里的设置。写入后再去 Lightroom 修改关键帧。'],
      written: ['去 Lightroom 修改关键帧', '在 Lightroom 中「从文件读取元数据」，按 ★★★★ 过滤后只调整关键帧，改完 ⌘S 存回文件。'],
      modified: ['读取 Lightroom 的改动', count + ' 个关键帧在 Lightroom 中保存过新值。读取后才能做自动过渡。'],
      synced: ['已同步', '关键帧和 Lightroom 一致，可以进入自动过渡。'],
      conflict: ['两边都改过同一帧', count + ' 个关键帧在 Lapse 和 Lightroom 里都被修改过。选择保留哪一边。']
    }[state];
    var blockWrite = state === 'modified';
    var menuItems = [
      { label: state === 'conflict' ? '用 Lapse 的值覆盖' : '写入 XMP', icon: 'upload', onSelect: p.onWrite, disabled: blockWrite,
        tone: state === 'conflict' ? 'danger' : undefined,
        hint: blockWrite ? '会覆盖 Lightroom 中 ' + count + ' 个关键帧的改动，先读取' : state === 'conflict' ? 'Lightroom 里的改动会丢失' : '把 Lapse 的关键帧写进 .xmp',
        hintTone: blockWrite ? 'attention' : undefined },
      { label: '重新读取全部元数据', icon: 'sync', onSelect: p.onReload, hint: '忽略缓存，重新扫描 1,248 个 .xmp' },
      '-',
      { label: '在 Lightroom 中显示', icon: 'external', onSelect: p.onReveal }
    ];
    var primary = state === 'modified' ? h(Button, { variant: 'primary', icon: 'download', onClick: p.onReload }, '读取 Lightroom 改动')
      : state === 'unwritten' ? h(Button, { variant: 'primary', icon: 'upload', onClick: p.onWrite }, '写入 XMP')
      : state === 'conflict' ? h(Button, { variant: 'primary', icon: 'download', onClick: p.onReload }, '用 Lightroom 的值')
      : h(Button, { variant: state === 'written' ? 'default' : 'quiet', icon: 'external', onClick: p.onReveal }, '在 Lightroom 中显示');
    return h('div', { className: cx('lp-lr', 'is-' + state, p.className) },
      h('div', { className: 'lp-lr__head' },
        h('div', { className: 'lp-lr__app' },
          h('span', { className: 'lp-lr__name' }, 'Lightroom Classic'),
          h('span', { className: 'lp-lr__sub' }, p.folder || '~/Pictures/2026-10-03 江之岛日落')),
        state === 'synced' ? null : h(SyncBadge, { state: state, count: count, onClick: state === 'modified' ? p.onReload : undefined, action: state === 'modified' ? '读取' : undefined, title: state === 'modified' ? '读取 Lightroom 改动' : undefined })),
      h('div', { className: 'lp-lr__now' },
        h('span', { className: 'lp-lr__nowtitle' }, state === 'synced' ? h(Icon, { name: 'done', size: 14 }) : null, NOW[0]),
        h('span', { className: 'lp-lr__nowdesc' }, NOW[1])),
      h('div', { className: 'lp-lr__actions' },
        primary,
        h(Menu, { items: menuItems, label: 'Lightroom 操作', align: 'left', defaultOpen: p.menuOpen })),
      h('button', { type: 'button', className: 'lp-lr__more', 'aria-expanded': full[0], onClick: function () { full[1](!full[0]); } },
        h(Icon, { name: full[0] ? 'chevron-down' : 'chevron-right', size: 12 }), full[0] ? '收起步骤' : '查看完整步骤'),
      full[0] ? h('ul', { className: 'lp-lr__steps' }, LR_STEPS.map(function (s, i) {
        var st = i < cur ? 'done' : i === cur ? 'current' : 'todo';
        return h('li', { key: i, className: 'lp-lr__step is-' + st },
          h('span', { className: 'lp-lr__mark', 'aria-hidden': true }, st === 'done' ? h(Icon, { name: 'done', size: 14 }) : st === 'current' ? h(Icon, { name: 'arrow-right', size: 12 }) : h('i', null)),
          h('span', { className: 'lp-lr__txt' }, h('b', null, s[0]), h('span', null, s[1])),
          h('span', { className: 'lp-sr' }, st === 'done' ? '（已完成）' : st === 'current' ? '（当前）' : ''));
      })) : null,
      p.plugin === null ? null : (function () {
        var plugin = p.plugin === undefined ? { installed: true, version: '0.1.0' } : p.plugin;
        return h('div', { className: cx('lp-lr__plugin', !plugin.installed && 'is-missing') },
          h(Icon, { name: plugin.installed ? 'check' : 'alert', size: 12 }),
          plugin.installed ? 'Lapse Export 插件 v' + plugin.version + ' 已安装' : 'Lapse Export 插件未安装 · 渲染前需要安装');
      })());
  }

  var api = {
    Icon: Icon, Button: Button, Menu: Menu, SegmentedControl: SegmentedControl, WorkflowSteps: WorkflowSteps, PanelSection: PanelSection,
    SyncBadge: SyncBadge, ExifReadout: ExifReadout, ParamSlider: ParamSlider, Progress: Progress, Viewer: Viewer,
    FilmStrip: FilmStrip, LumaTimeline: LumaTimeline, FrameTable: FrameTable, LightroomBridge: LightroomBridge,
    Scene: Scene, demoSequence: demoSequence, filmRange: filmRange, skyAt: skyAt,
    format: { signed: signed, clock: clock, pad: pad, thousands: thousands, syncLabel: syncLabel },
    WORKFLOW_STEPS: STEPS
  };
  window.Lapse = Object.assign(window.Lapse || {}, api);
})();
