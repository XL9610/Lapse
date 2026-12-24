// The control panel (UI-R1, UI-R1a): one React state value, the whole JSON state from Python.
// Python calls window.lapse.setState(<JSON text>) after every change; nothing is computed here
// except the panel scale (UI-R16), which parameter the - / + keys change (UI-R1) and the dragged
// frame of the scope (UI-R18). A progress tick or a played frame arrives as a patch of the state
// the page holds (merge below), never as a different state.
(function () {
  const html = htm.bind(React.createElement);
  let apply = null;
  let pending = null;
  let shown = null;

  // The words of the page come with the state (I18N-R5): `lang` and `strings`, by id. A string
  // takes {name} parameters; `tn` picks the .one or .other id by the count.
  let lang = 'zh';
  let strings = {};
  const S = (id, params) => {
    const text = strings[id];
    return params === undefined
      ? text
      : text.replace(/\{(\w+)(:,)?\}/g, (_, name, comma) =>
          comma ? params[name].toLocaleString('en-US') : params[name]
        );
  };
  const tn = (id, count) => S(id + (count === 1 ? '.one' : '.other'), { count });

  let bridge = null;
  const call = (name, ...args) => {
    if (bridge !== null) {
      bridge[name](...args);
    }
  };

  // The hover hint lives in a layer on <body>, a sibling of #root, outside the scaled panel, so no
  // screen or key covers it (UI-R12).
  const layer = document.createElement('div');
  layer.className = 'layer';
  document.body.appendChild(layer);

  const SETTERS = {
    level_enabled: 'set_level_enabled',
    level_strength: 'set_level_strength',
    threshold: 'set_deflicker_threshold',
    radius: 'set_deflicker_radius',
    strength: 'set_deflicker_strength',
    range_in: 'set_range_in',
    range_out: 'set_range_out',
    curve: 'set_curve',
  };

  // key, the class of the heading (its text is column.<key>)
  const COLUMNS = [
    ['index', ''],
    ['file', ''],
    ['time', ''],
    ['shutter', ''],
    ['aperture', ''],
    ['iso', ''],
    ['key', ''],
    ['raw', 'r'],
    ['correction', 'r'],
    ['rendered', 'r'],
    ['score', 'r'],
    ['flags', 'flag'],
  ];

  // id (its text is web.legend.<id>), the swatch class and its colour (the design's curve colours
  // on the light panel)
  const LEGEND = [
    ['raw', 'line', { borderTopColor: '#7f9d8a', borderTopWidth: '1px' }],
    ['target', 'line', { borderTopColor: '#22221f', borderTopWidth: '3px' }],
    ['rendered', 'line', { borderTopColor: '#2f9e6a' }],
    ['deflick', 'dots', { borderTopColor: '#4a9bd4' }],
    ['keys', 'diamond', null],
    ['suspect', 'bar', null],
  ];

  // the source ids (their names are source.name.<id>)
  const SOURCES = ['browse', 'visual', 'deflick'];

  // how close to a trim line a press must be to drag that end of the clip range (UI-R24), in px
  const TRIM_REACH = 8;

  // the key and the id of its word (web.hint.<id>)
  const HINTS = [
    ['1', 'add_key'],
    ['0', 'remove'],
    ['SPACE', 'play'],
    ['← →', 'step'],
    ['I', 'in'],
    ['O', 'out'],
  ];

  // The clip range as the page shows it while an end is dragged (UI-R24, UI-R1): the range, the
  // frame count and the film length, from the state's fps; the same words and rounding as the state.
  // Only the interval of the full range (UI-R14) waits for the state after the release.
  const pad4 = (n) => String(n).padStart(4, '0');
  function withTrim(state, trim) {
    const project = state.project;
    if (trim === null || project === null) {
      return state;
    }
    const frames = trim.last - trim.first + 1;
    const seconds = Math.floor((frames / state.range.fps) * 10 + 0.5) / 10;
    const steps = state.steps.map((step) => {
      const range = step.display.range;
      if (step.step !== 1 || !range) {
        return step;
      }
      const text = S('range.display', {
        frames: tn('range.frames', frames),
        seconds: seconds.toFixed(1),
      });
      const parameters = step.display.parameters.map((p) =>
        p.key === 'range_in'
          ? { ...p, value: trim.first, text: pad4(trim.first) }
          : p.key === 'range_out'
          ? { ...p, value: trim.last, text: pad4(trim.last) }
          : p
      );
      return { ...step, display: { ...step.display, parameters, range: { ...range, text } } };
    });
    const whole = trim.first === 0 && trim.last === project.table.frames.length - 1;
    const [start, end] = [trim.first, trim.last].map((frame) => project.scope.time[frame]);
    const caption =
      project.caption === ''
        ? ''
        : [
            tn('caption.frames', frames),
            ...(whole ? [] : [S('caption.clip', { first: pad4(trim.first), last: pad4(trim.last) })]),
            ...(start && end ? [start.slice(11, 16) + '\u2013' + end.slice(11, 16)] : []),
          ].join(' \u00b7 ');
    return { ...state, steps, project: { ...project, clip_range: [trim.first, trim.last], caption } };
  }

  // The data attributes of a tip: its text (the first line says what the thing is, the second its
  // state), whether the state needs action (amber) and whether the target sits on a display
  // screen (a thin ring, UI-R12).
  const tipOf = (tip, screen) => ({
    'data-tip': tip.text,
    'data-tip-alert': tip.alert ? 'true' : 'false',
    'data-tip-screen': screen ? 'true' : 'false',
  });
  const readTip = (element) => ({
    text: element.getAttribute('data-tip'),
    alert: element.getAttribute('data-tip-alert') === 'true',
    screen: element.getAttribute('data-tip-screen') === 'true',
    rect: element.getBoundingClientRect(),
  });
  const sameTip = (a, b) => a.text === b.text && a.alert === b.alert && a.screen === b.screen;
  const TIP_GAP = 10;

  // One dark label in the layer, 500 ms after the pointer enters an element with data-tip
  // (UI-R12). The pointer is a turned square on the edge facing the target; the box goes above the
  // target when there is no room below.
  function Tip({ tip }) {
    const node = React.useRef(null);
    const nib = React.useRef(null);
    const [what, ...rest] = tip.text.split('\n');
    React.useLayoutEffect(() => {
      const box = node.current.getBoundingClientRect();
      const rect = tip.rect;
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - box.width - 8));
      const below = rect.bottom + TIP_GAP + box.height <= window.innerHeight - 8;
      const top = below ? rect.bottom + TIP_GAP : rect.top - TIP_GAP - box.height;
      const aim = rect.left + Math.min(22, rect.width / 2);
      node.current.style.left = left + 'px';
      node.current.style.top = Math.max(8, top) + 'px';
      node.current.setAttribute('data-side', below ? 'below' : 'above');
      nib.current.style.left = Math.max(10, Math.min(aim - left, box.width - 20)) - 5 + 'px';
    }, [tip]);
    return ReactDOM.createPortal(
      html`<div class="tip" role="tooltip" ref=${node} data-ring=${tip.screen ? 'true' : 'false'}>
        <span class="nib" ref=${nib} data-nib=""></span>
        <span class="what">${what}</span>
        ${rest.length === 0
          ? null
          : html`<span class="state" data-alert=${tip.alert ? 'true' : 'false'}>${rest.join('\n')}</span>`}
      </div>`,
      layer
    );
  }

  function useTips() {
    const [tip, setTip] = React.useState(null);
    const target = React.useRef(null);
    const timer = React.useRef(null);
    React.useEffect(() => {
      const hide = () => {
        clearTimeout(timer.current);
        target.current = null;
        ReactDOM.flushSync(() => setTip(null));
      };
      const over = (e) => {
        const next = e.target.closest ? e.target.closest('[data-tip]') : null;
        if (next === target.current) {
          return;
        }
        hide();
        if (next !== null) {
          target.current = next;
          timer.current = setTimeout(() => {
            ReactDOM.flushSync(() =>
              setTip(readTip(next))
            );
          }, 500);
        }
      };
      const out = (e) => {
        // Moving onto another element is handled by pointerover; only leaving the window hides here.
        if (e.relatedTarget === null) {
          hide();
        }
      };
      document.addEventListener('pointerover', over);
      document.addEventListener('pointerout', out);
      document.addEventListener('pointerdown', hide);
      document.addEventListener('scroll', hide, true);
      window.addEventListener('blur', hide);
      return () => {
        clearTimeout(timer.current);
        document.removeEventListener('pointerover', over);
        document.removeEventListener('pointerout', out);
        document.removeEventListener('pointerdown', hide);
        document.removeEventListener('scroll', hide, true);
        window.removeEventListener('blur', hide);
      };
    }, []);
    // The state removed the target (drop the label) or re-worded it (the label follows its text).
    React.useEffect(() => {
      if (target.current === null) {
        return;
      }
      if (!target.current.isConnected || !target.current.hasAttribute('data-tip')) {
        clearTimeout(timer.current);
        target.current = null;
        setTip(null);
      } else if (tip !== null && !sameTip(readTip(target.current), tip)) {
        setTip(readTip(target.current));
      }
    });
    return tip;
  }

  // UI-R16: the panel is drawn at least 1600 x 860 px, scaled down to fit the window's width and
  // height, not below 0.8; a smaller window scrolls. A larger one gives the room to the screens.
  function readLayout() {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const scale = Math.max(0.8, Math.min(1, vw / 1600, vh / 860));
    const width = Math.max(vw / scale, 1600);
    const height = Math.max(vh / scale, 860);
    return { vw, vh, scale, width, height };
  }

  function useLayout() {
    const [layout, setLayout] = React.useState(readLayout);
    React.useEffect(() => {
      const onResize = () => setLayout(readLayout());
      window.addEventListener('resize', onResize);
      return () => window.removeEventListener('resize', onResize);
    }, []);
    return layout;
  }

  // The English interface shows only the code of a section (I18N-R7), the Chinese one the code and
  // the name (web.section.<id>).
  const labelWith = (label, name) => (lang === 'en' ? label : html`${label} <b>${name}</b>`);

  function Section({ id, label, style, aside, children }) {
    return html`<div class="section" data-section=${id} style=${style}>
      <span class="lbl">${labelWith(label, S('web.section.' + id))}</span>
      ${aside}
      ${children}
    </div>`;
  }

  function Lamp({ color }) {
    return html`<span class="lamp" data-lamp=${color}></span>`;
  }

  // The path screen only shows (UI-R13): the parent path dim, the folder name bright, the caption
  // on the right. A long parent path is cut at its left end (the mark after it keeps the
  // trailing separator in place in the right-to-left box).
  function TopBar({ state }) {
    const project = state.project;
    const tools = state.tools;
    return html`<div class="topbar">
      <span class="brand">LAPSE</span>
      ${project === null
        ? html`<div class="scr namescreen" data-empty="true" data-name="">
            <span class="name">${S('web.top.no_folder')}</span>
          </div>`
        : html`<div class="scr namescreen" data-empty="false" data-name="">
            <span class="parent mono">\u200e${project.parent}\u200e</span>
            <span class="name">${'\u200e' + project.name + '\u200e'}</span>
            <span class="meta mono">${project.caption}</span>
          </div>`}
      <span class="grow"></span>
      ${['lightcraft', 'ffmpeg'].map(
        (id) => html`<span class="lbl tool" data-tool=${id} data-on=${tools[id].on ? 'true' : 'false'}
          ...${tipOf({ text: tools[id].tip, alert: tools[id].tip_alert }, false)} key=${id}>
          <${Lamp} color=${tools[id].on ? 'green' : 'off'} />${tools[id].label}
        </span>`
      )}
      <button class="key setupkey" data-settings-key=""
        ...${tipOf({ text: S('web.top.settings_tip'), alert: false }, false)}
        onClick=${() => call('open_settings')}>${S('web.top.settings')}</button>
    </div>`;
  }

  // The log rows (UI-R3, UI-R17): a native scroller with a spacer of rows * 22 px and only the rows
  // near the view in the DOM. It follows the current frame; a scroll the user makes (wheel,
  // scrollbar, keys) pauses that, a scroll the code made itself does not: only a scroll right
  // after user input counts, however the layout settles.
  const ROW_HEIGHT = 22;
  const OVERSCAN = 6;

  const Row = React.memo(function Row({ table, i, current, top }) {
    const cells = table.cells;
    const hot = table.marks[i];
    const cell = (key, cls, shown) => {
      const value = cells[key][i];
      return value === null
        ? html`<span class="nil" data-col=${key}>·</span>`
        : html`<span class=${cls} data-col=${key}>${shown === undefined ? value : shown}</span>`;
    };
    // a key frame out of the clip range is drawn hollow (KF-R3, UI-R24)
    const keyShown = cells.key[i] === '◆' && !table.inside[i] ? '◇' : undefined;
    const over = table.over.includes(i);
    return html`<div class="lrow" data-frame=${table.frames[i]} data-current=${current ? 'true' : 'false'}
      data-odd=${i % 2 ? 'true' : 'false'} data-outside=${table.inside[i] ? 'false' : 'true'}
      style=${{ top: top + 'px' }} onClick=${() => call('set_frame', table.frames[i])}>
      ${cell('index')}${cell('file', 'dim')}${cell('time')}${cell('shutter')}${cell('aperture', 'dim')}
      ${cell('iso')}${cell('key', '', keyShown)}${cell('raw', 'r')}${cell('correction', 'r dim')}${cell('rendered', 'r')}
      <span class=${over ? 'r over' : cells.score[i] === null ? 'nil r' : 'r dim'} data-col="score"
        data-over=${over ? 'true' : 'false'}>${cells.score[i] === null ? '·' : cells.score[i]}</span>
      <span class="flag" data-col="flags">${hot.join(' ')}</span>
    </div>`;
  });

  function Log({ state }) {
    const tips = state.tips.columns;
    const project = state.project;
    const dialog = dialogOf(state) !== null;
    const dialogOpen = React.useRef(false);
    dialogOpen.current = dialog;
    const table = project === null ? null : project.table;
    const rows = table === null ? 0 : table.rows;
    const frame = project === null ? 0 : project.frame;
    const scroller = React.useRef(null);
    const touched = React.useRef(false);
    const untouch = React.useRef(null);
    const seen = React.useRef(null);
    const [following, setFollowing] = React.useState(true);
    const [view, setView] = React.useState({ top: 0, height: 0 });
    const row = rows === 0 ? -1 : table.frames.indexOf(frame);
    // user input marks the scrolls that follow as the user's: wheel, keys and touch for a moment,
    // a press (the scrollbar) until it is released
    const touch = (hold) => {
      touched.current = true;
      clearTimeout(untouch.current);
      if (!hold) {
        untouch.current = setTimeout(() => {
          touched.current = false;
        }, 150);
      }
    };
    const press = (e) => {
      if (e.target !== e.currentTarget) {
        return; // a row, not the scrollbar
      }
      touch(true);
      const done = () => {
        window.removeEventListener('pointerup', done);
        window.removeEventListener('pointercancel', done);
        touch(false);
      };
      window.addEventListener('pointerup', done);
      window.addEventListener('pointercancel', done);
    };
    // scroll keys go to the scroller the user last clicked without focusing it, so listen on the window
    React.useEffect(() => {
      // Space and ArrowLeft/Right belong to the transport (App), not to the log
      const keys = ['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End'];
      const onKey = (e) => {
        // typed on a control (Space presses a focused button) a key does not scroll the log
        const control = e.target.closest ? e.target.closest('button, input, select, textarea, [contenteditable]') : null;
        if (!dialogOpen.current && control === null && !e.ctrlKey && !e.altKey && !e.metaKey && keys.includes(e.key)) {
          touch(false);
        }
      };
      window.addEventListener('keydown', onKey, true);
      return () => window.removeEventListener('keydown', onKey, true);
    }, []);
    const put = (top) => {
      const element = scroller.current;
      if (element === null) {
        return;
      }
      element.scrollTop = Math.min(Math.max(top, 0), element.scrollHeight - element.clientHeight);
      setView({ top: element.scrollTop, height: element.clientHeight });
    };
    // keep the current row as near the middle as the list allows (UI-R17)
    const reveal = () => {
      const element = scroller.current;
      if (element !== null && row >= 0) {
        put(row * ROW_HEIGHT - (element.clientHeight - ROW_HEIGHT) / 2);
      }
    };
    const resume = () => {
      touched.current = false;
      clearTimeout(untouch.current);
      setFollowing(true);
      reveal();
    };
    React.useLayoutEffect(() => {
      const element = scroller.current;
      if (element === null) {
        return undefined;
      }
      setView({ top: element.scrollTop, height: element.clientHeight });
      const observer = new ResizeObserver(() => setView({ top: element.scrollTop, height: element.clientHeight }));
      observer.observe(element);
      return () => observer.disconnect();
    }, [project === null]);
    React.useLayoutEffect(() => {
      if (seen.current !== frame) {
        seen.current = frame;
        setFollowing(true);
        reveal();
      } else if (following) {
        reveal();
      }
    }, [frame, rows, view.height]);
    const onScroll = (e) => {
      const top = e.currentTarget.scrollTop;
      if (touched.current) {
        setFollowing(false);
      }
      setView({ top, height: e.currentTarget.clientHeight });
    };
    const first = Math.max(0, Math.floor(view.top / ROW_HEIGHT) - OVERSCAN);
    const last = Math.min(rows, Math.ceil((view.top + view.height) / ROW_HEIGHT) + OVERSCAN);
    const shown = [];
    for (let i = first; i < last; i++) {
      shown.push(html`<${Row} key=${table.frames[i]} table=${table} i=${i} current=${i === row}
        top=${i * ROW_HEIGHT} />`);
    }
    const above = !following && row >= 0 && row * ROW_HEIGHT + ROW_HEIGHT <= view.top;
    const below = !following && row >= 0 && row * ROW_HEIGHT >= view.top + view.height;
    const label = String(frame).padStart(4, '0');
    // while the shooting info is read the state says so; none (older state, no folder): no data
    const lines = project !== null && typeof project.log_note === 'string' ? project.log_note : '';
    const note = lines !== '' ? lines : S('web.log.no_data');
    // no label with no folder, or in a state that lacks the key (a patch over an older state)
    const metered = project === null || !project.meter_label ? '' : project.meter_label;
    const meta =
      metered !== ''
        ? metered
        : rows === 0
        ? ''
        : tn('web.log.keyframes', table.cells.key.filter((k, i) => k === '◆' && table.inside[i]).length);
    const aside = !following && rows > 0
      ? html`<span class="lbl followlbl" data-follow-label=""><b>${S('web.log.paused')}</b></span>
          <button class="key back" data-back="" onClick=${resume}>
            <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6"
              stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 10V2.5M2.8 5.5 6 2.3l3.2 3.2"></path></svg>
            ${S('web.log.back')} <span class="mono num">${label}</span>
          </button>`
      : html`<span class="lbl meta" data-meta="">${meta}</span>`;
    return html`<${Section} id="log" label="LOG" aside=${aside}
      style=${{ gridColumn: 3, gridRow: 2 }}>
      <div class="scr log">
        <div class="row head">
          ${COLUMNS.map(
            ([key, cls]) => html`<span class=${cls} ...${tipOf(tips[key], true)} key=${key}>${S('column.' + key)}</span>`
          )}
        </div>
        ${[216, 360, 582].map(
          (left) => html`<div class="vline" aria-hidden="true" style=${{ left: left + 'px' }} key=${left}></div>`
        )}
        ${rows === 0 ? html`<div class="nodata">${note}</div>` : null}
        <div class="rows" ref=${scroller} onScroll=${onScroll} onWheelCapture=${() => touch(false)}
          onTouchStartCapture=${() => touch(false)}
          onPointerDownCapture=${press} data-follow=${following ? 'on' : 'paused'}
          data-rows-rendered=${shown.length} data-rows=${rows}>
          <div class="spacer" style=${{ height: rows * ROW_HEIGHT + 'px' }}>${shown}</div>
        </div>
        ${above
          ? html`<button class="pointer up" data-pointer="above" onClick=${resume}>${S('web.log.above', { label })}</button>`
          : null}
        ${below
          ? html`<button class="pointer down" data-pointer="below" onClick=${resume}>${S('web.log.below', { label })}</button>`
          : null}
      </div>
    <//>`;
  }

  // The folder screen (UI-R21): 最近 on top, then the tree from the root, in one scroller. Every
  // row, count, dot, flag and tip comes from state.folders and state.recent; the page keeps only
  // which folders are expanded, the scroll position and which folders it already asked for. The
  // tree is virtualised like the log.
  const FOLDER_ROW = 26;
  const FOLDER_GAP = 10;

  const FolderRow = React.memo(function FolderRow({ row, level, open, recent, top, onLoad, onToggle }) {
    const missing = recent && !row.found;
    const dim = recent ? missing : row.dim;
    const photos = row.count !== null && row.count > 0;
    const split = !recent && photos && row.children;
    const whole = !recent && !photos && row.children;
    const tri = open ? '\u25be' : '\u25b8';
    const dot = row.lapse ? '\u25cf' : '';
    const act = () => {
      if (recent) {
        if (!missing && !row.current) {
          call('click_recent', row.path);
        }
      } else if (whole) {
        onToggle(row.path);
      } else if (photos && !row.dim && !row.current) {
        onLoad(row.path);
      }
    };
    const chip = missing
      ? html`<span class="fmiss mono">${S('web.folders.missing')}</span>`
      : photos
        ? html`<span class="fchip mono">${row.count}</span>`
        : null;
    const mark = (text, cls) => html`<span class=${'fmark mono' + (cls ? ' ' + cls : '')}>${text}</span>`;
    // the root's name is a whole path: cut short at its start, so the folder's own name stays
    const name = level === 0 && !recent
      ? html`<span class="fname tail">${'\u200e' + row.name + '\u200e'}</span>${chip}`
      : html`<span class="fname">${row.name}</span>${chip}`;
    const clickable = recent ? !missing && !row.current : whole || (photos && !row.dim && !row.current);
    return html`<div class="frow" data-folder=${row.path} data-level=${level}
      data-current=${row.current ? 'true' : 'false'} data-dim=${dim ? 'true' : 'false'}
      data-lapse=${row.lapse ? 'true' : 'false'} data-open=${open ? 'true' : 'false'}
      style=${{ paddingLeft: 10 + level * 12 + 'px', top: top === undefined ? undefined : top + 'px' }}
      ...${tipOf({ text: row.tip, alert: row.tip_alert }, false)}>
      ${split
        ? html`${dot ? mark(dot, 'dot') : null}<button class="ftri fmark mono" aria-label=${S('web.folders.toggle')}
            aria-expanded=${open ? 'true' : 'false'} onClick=${() => onToggle(row.path)}>${tri}</button>
          <button class="fmain" data-name="" onClick=${act} aria-disabled=${clickable ? 'false' : 'true'}>${name}</button>`
        : html`<button class="fmain" data-name="" onClick=${act} aria-disabled=${clickable ? 'false' : 'true'}>
            ${dot ? mark(dot, 'dot') : mark(whole || row.children ? tri : '')}
            ${dot && row.children ? mark(tri) : null}${name}
          </button>`}
    </div>`;
  });

  function Folders({ state }) {
    const folders = state.folders;
    const recent = state.recent;
    const footage = state.project === null ? null : state.project.footage;
    const scroller = React.useRef(null);
    const asked = React.useRef(new Set());
    const askedFor = React.useRef(undefined);
    const [view, setView] = React.useState({ top: 0, height: 0 });
    // the paths the user changed; the root starts expanded
    const [flips, setFlips] = React.useState({});
    const isOpen = (path) => (path in flips ? flips[path] : path === folders.root);
    const onToggle = React.useCallback((path) => {
      setFlips((old) => ({ ...old, [path]: !(path in old ? old[path] : path === folders.root) }));
    }, [folders.root]);
    const onLoad = React.useCallback((path) => call('load_folder', path), []);

    // the visible tree as one flat list; `missing` are expanded folders whose listing is not here
    const { list, missing } = React.useMemo(() => {
      const out = [];
      const wanted = [];
      const walk = (row, level) => {
        const open = isOpen(row.path);
        out.push({ row, level, open });
        if (!open) {
          return;
        }
        const children = folders.rows[row.path];
        if (children === undefined) {
          wanted.push(row.path);
          out.push({ wait: row.path, level: level + 1 });
        } else {
          children.forEach((child) => walk(child, level + 1));
        }
      };
      walk(folders.top, 0);
      return { list: out, missing: wanted };
    }, [folders, flips]);

    // Ask for what is missing, once per path until the folder changes (a folder change drops the
    // requests still in flight, and the page then asks again).
    React.useEffect(() => {
      if (askedFor.current !== footage) {
        askedFor.current = footage;
        asked.current.clear();
      }
      Array.from(asked.current).forEach((path) => {
        if (folders.rows[path] !== undefined) {
          asked.current.delete(path);
        }
      });
      missing.forEach((path) => {
        if (!asked.current.has(path)) {
          asked.current.add(path);
          call('list_folders', path);
        }
      });
    }, [missing, footage, folders.rows]);

    React.useEffect(() => {
      let last = 0;
      const onFocus = () => {
        const now = Date.now();
        if (now - last >= 1000) {
          last = now;
          call('refresh_folders');
        }
      };
      window.addEventListener('focus', onFocus);
      return () => window.removeEventListener('focus', onFocus);
    }, []);

    React.useLayoutEffect(() => {
      const element = scroller.current;
      const measure = () => setView({ top: element.scrollTop, height: element.clientHeight });
      measure();
      const observer = new ResizeObserver(measure);
      observer.observe(element);
      return () => observer.disconnect();
    }, []);

    const head = recent.length === 0 ? 0 : FOLDER_ROW * (recent.length + 1) + FOLDER_GAP;
    const first = Math.max(0, Math.floor((view.top - head) / FOLDER_ROW) - OVERSCAN);
    const last = Math.min(list.length, Math.ceil((view.top + view.height - head) / FOLDER_ROW) + OVERSCAN);
    const shown = [];
    for (let i = first; i < last; i += 1) {
      const item = list[i];
      shown.push(
        item.wait === undefined
          ? html`<${FolderRow} key=${item.row.path} row=${item.row} level=${item.level} open=${item.open}
              recent=${false} top=${i * FOLDER_ROW} onLoad=${onLoad} onToggle=${onToggle} />`
          : html`<div class="frow wait" key=${'wait:' + item.wait} data-level=${item.level} data-wait=""
              style=${{ paddingLeft: 10 + item.level * 12 + 'px', top: i * FOLDER_ROW + 'px' }}>
              <span class="fmark mono"></span><span class="fname">${S('web.folders.reading')}</span></div>`
      );
    }
    return html`<${Section} id="folders" label="FOLDERS"
      style=${{ gridColumn: 1, gridRow: '2 / 5' }}>
      <div class="scr folders" data-folders="">
        <div class="fscroll" ref=${scroller} data-rows-rendered=${shown.length} data-rows=${list.length}
          onScroll=${(e) => setView({ top: e.currentTarget.scrollTop, height: e.currentTarget.clientHeight })}>
          ${recent.length === 0
            ? null
            : html`<div class="frow fhead mono" data-recent-head="">${S('web.folders.recent')}</div>
              ${recent.map(
                (item) => html`<${FolderRow} key=${'recent:' + item.path} row=${item} level=${0} open=${false}
                  recent=${true} />`
              )}
              <div class="fgap"></div>`}
          <div class="ftree" style=${{ height: list.length * FOLDER_ROW + 'px' }}>${shown}</div>
        </div>
      </div>
    <//>`;
  }

  // The three source keys sit at the right of the monitor's label row (UI-R5): the chosen one is
  // pressed with a green lamp, the small text is the source's state when it is not normal.
  function Sources({ state }) {
    const project = state.project;
    return html`<div class="sources" role="radiogroup" aria-label=${S('web.sources.label')}>
      ${SOURCES.map((id, i) => {
        const source = project === null ? null : project.sources[i];
        const current = source !== null && source.current;
        const sub = source === null || source.state === S('source.state.normal') ? '' : source.state;
        return html`<button class=${'key source' + (current ? ' on' : '') + (source === null ? ' off' : '')}
          key=${id} data-source=${id} role="radio" aria-checked=${current ? 'true' : 'false'}
          aria-disabled=${source === null ? 'true' : 'false'} data-state=${source === null ? '' : source.state}
          data-state-code=${source === null ? '' : source.state_code}
          ...${tipOf(state.tips.sources[id], false)} onClick=${() => source !== null && call('set_source', id)}>
          <${Lamp} color=${current ? 'green' : 'off'} /><span class="sname">${S('source.name.' + id)}</span>
          <span class="ssub mono" data-amber=${sub === S('state.stale') ? 'true' : 'false'}>${sub}</span>
        </button>`;
      })}
    </div>`;
  }

  // The reference region keys (UI-R25) at the left of the source keys: 参考区域 with the small text
  // 整帧 or 已设 (it enters and leaves the selection mode) and, in the mode with a region set, 清除.
  // Under a dialog (settings, diagnostics, export) the keys do nothing: the dialog owns the input.
  function RegionKeys({ region, dialog }) {
    if (region === null) {
      return null;
    }
    const pressable = region.can_edit;
    return html`<div class="regionkeys">
      <button class=${'key regionkey' + (region.active ? ' on' : '') + (pressable ? '' : ' off')}
        data-region-key="" aria-pressed=${region.active ? 'true' : 'false'} aria-disabled=${pressable ? 'false' : 'true'}
        data-region-state=${region.current === null ? 'whole' : 'set'}
        ...${tipOf({ text: region.tip, alert: region.tip_alert }, false)}
        onClick=${() => pressable && !dialog && call(region.active ? 'leave_region' : 'enter_region')}>
        <span class="sname">${region.label}</span><span class="ssub mono">${region.small}</span>
      </button>
      ${region.clear
        ? html`<button class="key regionkey" data-region-clear=""
            ...${tipOf({ text: region.clear_tip, alert: false }, false)}
            onClick=${() => !dialog && call('clear_region')}><span class="sname">${region.clear_label}</span></button>`
        : null}
    </div>`;
  }

  // Selection mode (UI-R25 item 2): press on the photo and drag to draw a rectangle (kept inside the
  // photo, drawn as the pointer made it); the one save is at release, with the photo's own
  // coordinates. A plain click saves nothing; pointercancel and Esc drop the drag. After release the
  // rectangle stays until the state holds another region (or 600 ms), so a refusal shows the stored
  // one again. While a dialog is open (`dialog`: settings, diagnostics, export) the mode stays as it
  // is but takes no input: Esc belongs to the dialog and does not leave the mode, a press on the
  // photo starts nothing and a drag under way is dropped.
  const REGION_MOVE = 3;
  function useRegionDrag(region, dialog) {
    const [raw, setRaw] = React.useState(null);
    const gesture = React.useRef(null);
    const timer = React.useRef(null);
    const active = region !== null && region.active;
    const live = active && !dialog;
    const key = region === null ? '' : JSON.stringify(region.current);
    React.useEffect(() => {
      if (gesture.current === null) {
        setRaw(null);
      }
    }, [key, active]);
    const drop = () => {
      gesture.current = null;
      setRaw(null);
    };
    React.useEffect(() => {
      if (!live) {
        if (gesture.current !== null) {
          drop();
        }
        return undefined;
      }
      const onKey = (e) => {
        const typing = e.target.closest ? e.target.closest('input, textarea, select, [contenteditable]') : null;
        if (e.key !== 'Escape' || typing !== null) {
          return;
        }
        e.preventDefault();
        if (gesture.current !== null) {
          drop();
        } else {
          call('leave_region');
        }
      };
      window.addEventListener('keydown', onKey, true);
      return () => window.removeEventListener('keydown', onKey, true);
    }, [live]);
    React.useEffect(() => () => clearTimeout(timer.current), []);
    const clamp = (v) => Math.min(Math.max(v, 0), 1);
    const at = (e) => {
      const box = e.currentTarget.getBoundingClientRect();
      return { x: clamp((e.clientX - box.left) / box.width), y: clamp((e.clientY - box.top) / box.height), box };
    };
    const rectOf = (g) => ({
      x0: Math.min(g.from.x, g.to.x),
      y0: Math.min(g.from.y, g.to.y),
      x1: Math.max(g.from.x, g.to.x),
      y1: Math.max(g.from.y, g.to.y),
    });
    const handlers = !live
      ? {}
      : {
          onPointerDown: (e) => {
            if (e.button !== 0) {
              return;
            }
            e.currentTarget.setPointerCapture(e.pointerId);
            clearTimeout(timer.current);
            const p = at(e);
            gesture.current = { id: e.pointerId, from: p, to: p, moved: false };
            setRaw(null);
          },
          onPointerMove: (e) => {
            const g = gesture.current;
            if (g === null || g.id !== e.pointerId) {
              return;
            }
            const p = at(e);
            g.to = p;
            g.moved = g.moved || Math.abs(p.x - g.from.x) * p.box.width >= REGION_MOVE || Math.abs(p.y - g.from.y) * p.box.height >= REGION_MOVE;
            if (g.moved) {
              setRaw(rectOf(g));
            }
          },
          onPointerUp: (e) => {
            const g = gesture.current;
            if (g === null || g.id !== e.pointerId) {
              return;
            }
            gesture.current = null;
            if (e.currentTarget.hasPointerCapture(e.pointerId)) {
              e.currentTarget.releasePointerCapture(e.pointerId);
            }
            if (!g.moved) {
              setRaw(null);
              return;
            }
            const r = rectOf(g);
            setRaw(r);
            timer.current = setTimeout(() => setRaw(null), 600);
            call('set_region', r.x0, r.y0, r.x1, r.y1);
          },
          onPointerCancel: (e) => {
            if (gesture.current !== null && gesture.current.id === e.pointerId) {
              drop();
            }
          },
        };
    return { active, raw, handlers };
  }

  // The photo whole inside the black screen, its box has the photo's own ratio (UI-R5); the output
  // range is two amber lines over it and its label (EXP-R4).
  function Photo({ monitor, region, selecting }) {
    const crop = monitor.crop;
    const sides = crop !== null && crop.x1 - crop.x0 < 1;
    const pct = (v) => v * 100 + '%';
    const stored = region === null || region.current === null ? null
      : { x0: region.current[0], y0: region.current[1], x1: region.current[2], y1: region.current[3] };
    const framed = selecting.active ? (selecting.raw === null ? stored : selecting.raw) : null;
    return html`<div class="photo" data-photo="" data-selecting=${selecting.active ? 'true' : 'false'}
        style=${{ '--a': monitor.aspect }} ...${selecting.handlers}>
        <img src=${monitor.image} alt=${S('web.monitor.image_alt')} data-image="" />
        ${framed === null
          ? null
          : html`<div class="regionlayer"><div class="regionbox" data-region-box=""
              data-dragging=${selecting.raw === null ? 'false' : 'true'}
              style=${{ left: framed.x0 * 100 + '%', top: framed.y0 * 100 + '%',
                width: (framed.x1 - framed.x0) * 100 + '%', height: (framed.y1 - framed.y0) * 100 + '%' }}></div></div>`}
        ${crop === null
          ? null
          : sides
            ? html`<div class="crop v" data-crop="x0" style=${{ left: pct(crop.x0) }}></div>
                <div class="crop v" data-crop="x1" style=${{ left: pct(crop.x1) }}></div>
                <span class="croplbl mono" data-output="" style=${{ right: 'calc(' + pct(1 - crop.x1) + ' + 8px)', top: '6px' }}>${monitor.output}</span>`
            : html`<div class="crop h" data-crop="y0" style=${{ top: pct(crop.y0) }}></div>
                <div class="crop h" data-crop="y1" style=${{ top: pct(crop.y1) }}></div>
                <span class="croplbl mono" data-output="" style=${{ right: '8px', top: 'calc(' + pct(crop.y0) + ' + 6px)' }}>${monitor.output}</span>`}
      </div>
      <div class="mon tl mono" data-overlay="tl">
        <span class="badge" data-tag="">${monitor.source} · ${monitor.frame}</span>
        ${monitor.stale ? html`<span class="badge warn" data-stale="">${S('web.monitor.stale')}</span>` : null}
        ${typeof monitor.note === 'string' && monitor.note !== '' ? html`<span class="badge warn" data-note="">${monitor.note}</span>` : null}
      </div>
      ${region !== null && typeof region.note === 'string'
        ? html`<div class="mon note badge" data-region-note="">${region.note}</div>`
        : null}
      <div class="mon bl mono badge" data-overlay="bl">${monitor.exposure}</div>`;
  }

  // The key 导出诊断包 of a notice that reports a failure and of a failed export (DIAG-R5)
  function DiagnosticsKey({ state }) {
    return html`<button class="key diagnostics" data-export-diagnostics="" ...${tipOf(state.tips.controls.diagnostics, false)}
      onClick=${() => call('open_diagnostics')}>${S('web.diagnostics.export')}</button>`;
  }

  function Monitor({ state }) {
    const project = state.project;
    const standby = project === null;
    const monitor = standby ? null : project.monitor;
    const region = standby ? null : state.region;
    const dialog = dialogOf(state) !== null;
    const selecting = useRegionDrag(region, dialog);
    const quiet = state.notice !== null && state.notice.quiet === true;
    return html`<${Section} id="monitor" label="MONITOR"
      style=${{ gridColumn: '5 / -1', gridRow: 2 }}>
      <div class="monrow"><${RegionKeys} region=${region} dialog=${dialog} /><${Sources} state=${state} /></div>
      <div class="monitor">
        <div class="glass-screen" data-screen="">
          ${standby
            ? html`<div class="gridlines"></div>
                <div class="standby">
                  <span class="tag">STANDBY</span>
                  <span class="title">${S(state.folders.empty ? 'web.standby.empty_title' : 'web.standby.title')}</span>
                  <span class="hint wrap">${S(state.folders.empty ? 'web.standby.empty_hint' : 'web.standby.hint')}</span>
                </div>`
            : monitor.image === null
              ? html`<div class="nosignal" data-missing="">
                  <span class="tag">NO SIGNAL</span>
                  <span class="title">${monitor.missing}</span>
                  <span class="hint wrap" data-reason="">${monitor.reason}</span>
                </div>`
              : html`<${Photo} monitor=${monitor} region=${region} selecting=${selecting} />`}
          ${state.notice === null
            ? null
            : html`<div class="notice" role=${quiet ? 'status' : 'alert'} data-notice="" data-quiet=${quiet ? 'true' : 'false'}>
                <${Lamp} color=${quiet ? 'green' : 'amber'} />
                <span class="title" data-notice-title="">${state.notice.title}</span>
                <span class="text" data-notice-text="">${state.notice.text}</span>
                <span class="acts">
                  ${state.diagnostics.offer ? html`<${DiagnosticsKey} state=${state} />` : null}
                  ${typeof state.notice.action === 'object' && state.notice.action !== null
                    ? html`<button class=${quiet ? 'key releases' : 'key go repair'} data-notice-action=${state.notice.action.key}
                        ...${state.notice.action.key === 'remeter' && region !== null
                          ? tipOf({ text: region.remeter_tip, alert: false }, false)
                          : tipOf(state.tips.controls[state.notice.action.key], false)}
                        onClick=${() => call(state.notice.action.key)}>${state.notice.action.label}</button>`
                    : null}
                  <button class="key close" aria-label=${S('web.close')} ...${tipOf(state.tips.controls.close_notice, false)}
                    onClick=${() => call('dismiss_notice')}>${S('web.close')}</button>
                </span>
              </div>`}
          <div class="sheen"></div>
        </div>
      </div>
    <//>`;
  }

  function ProcessKey({ step, selected, onSelect }) {
    return html`<button class=${selected ? 'key step on' : 'key step'} data-step=${step.step}
      data-state=${step.state} data-state-code=${step.state_code} data-blocked=${step.blocked === null ? '' : step.blocked}
      data-suggested=${step.suggested ? 'true' : 'false'} data-dim=${step.dim ? 'true' : 'false'}
      aria-pressed=${selected} ...${tipOf({ text: step.tip, alert: step.tip_alert }, false)} onClick=${() => onSelect(step.step)}>
      <${Lamp} color=${step.lamp} />
      <span class="num">${step.step}</span>
      <span class="text">
        <span class="name">${step.name}</span>
        ${step.small === ''
          ? null
          : html`<span class="small" data-amber=${step.small_amber ? 'true' : 'false'}>${step.small}</span>`}
      </span>
    </button>`;
  }

  // The hover text of step 1's range line: the scan result, and why the range cannot be set when
  // it cannot (UI-R24 item 7).
  function rangeTip(display, range) {
    const reason = range.can_edit || range.reason === null ? '' : '\n' + range.reason;
    return display.scan + reason;
  }

  function Program({ state, selected, setSelected, param, setParam, touched }) {
    const step = state.steps.find((s) => s.step === selected);
    const display = step.display;
    const execute = step.execute;
    const parameters = display.parameters;
    const index = Math.min(param, Math.max(parameters.length - 1, 0));
    // a parameter's tip: what it is, then its value, or why none of them can change now
    const locked = typeof display.locked === 'string' ? display.locked : null;
    const paramTip = (p) => (locked === null
      ? { text: typeof p.tip === 'string' ? p.tip : p.label + '\n' + p.label + ' ' + p.text, alert: p.tip_alert === true }
      : { text: (typeof p.tip === 'string' ? p.tip.split('\n')[0] : p.label) + '\n' + locked, alert: true });
    // the tip of - and + ends with the highlighted parameter: its value, or why it cannot change
    const adjustTip = (tip) => {
      const p = parameters[index];
      return { text: tip.text.split('\n')[0] + '\n' + paramTip(p).text.split('\n')[1], alert: p.enabled === false };
    };
    const canAdjust = parameters.length > 0 && parameters[index].enabled !== false;
    const adjust = (direction) => {
      const p = parameters[index];
      const target = direction < 0 ? p.minus : p.plus;
      if (p.enabled !== false && target !== p.value) {
        call(SETTERS[p.key], target);
      }
    };
    const run = () => {
      if (!execute.enabled) {
        return;
      }
      if (execute.action === 'cancel') {
        call('cancel_step', step.step);
      } else if (execute.action === 'open_export') {
        call('open_export');
      } else if (execute.action === 'adopt_range') {
        call('adopt_suggested_range');
      } else if (execute.action === 'adopt_keys') {
        call('adopt_suggested_keyframes');
      } else if (execute.action === 'keep_all') {
        call('keep_all_frames');
      } else {
        call('run_step', step.step);
      }
    };
    const useCurrent = () => {
      if (parameters.length > 0) {
        call('set_range_from_cursor', parameters[index].key === 'range_in' ? 'in' : 'out');
      }
    };
    // step 1 with its range: the text (the range line, or the scan text while the suggestion is
    // pending) on the left, In over Out at the right end ('stack'), else 'false'
    const hasRange = step.step === 1 && display.range && parameters.length > 0;
    const layout = hasRange ? 'stack' : 'false';
    // step 4's three parameters are one block that is two rows high in English (UI-R25 item 5)
    const fields = parameters.map(
      (p, i) => html`<button class=${p.enabled === false ? 'fld off' : 'fld'} key=${p.key} data-param=${p.key}
        aria-pressed=${i === index} aria-disabled=${p.enabled === false ? 'true' : 'false'}
        ...${typeof p.tip === 'string' ? tipOf(paramTip(p), true) : {}}
        onClick=${() => p.enabled !== false && setParam(i)}>${p.label} ${p.text}</button>`
    );
    const executeClass = execute.style === 'orange' ? 'key execute go' : execute.enabled ? 'key execute' : 'key execute off';
    return html`<${Section} id="program" label="PROGRAM" style=${{ gridColumn: 3, gridRow: 4 }}>
      <div class="keys">
        ${state.steps.map(
          (s) => html`<${ProcessKey} key=${s.step} step=${s} selected=${s.step === selected}
            onSelect=${(n) => {
              touched.current = true;
              setSelected(n);
              setParam(0);
            }} />`
        )}
        <button class=${executeClass} data-execute="" data-style=${execute.style}
          aria-disabled=${execute.enabled ? 'false' : 'true'} data-action=${execute.action === null ? '' : execute.action}
          ...${tipOf({ text: execute.tip, alert: execute.tip_alert }, false)} onClick=${run}>
          <span class="label">${execute.label}</span>
          ${execute.sub === '' ? null : html`<span class="sub">${execute.sub}</span>`}
        </button>
      </div>
      <div class="stripline">
        <div class="scr strip" data-display=${step.step} data-ranged=${layout}>
          <span class="title">${display.title}</span>
          ${display.range && !display.range.undecided
            ? html`<span class="text" data-tone="plain" data-range=""
                ...${tipOf({ text: rangeTip(display, state.range), alert: !state.range.can_edit }, true)}>${display.range.text}</span>`
            : html`<span class="text" data-tone=${display.tone}>${display.text}</span>`}
          ${display.bar === null
            ? html`<span class="grow"></span>`
            : html`<span class="bar" data-bar=""><span
                  style=${{ width: (display.bar.percent === null ? 0 : display.bar.percent) + '%' }}></span></span>
                <span class="figure">${display.bar.text}</span>`}
          ${step.step === 4 && parameters.length === 3 ? html`<span class="params" data-params="">${fields}</span>` : fields}
        </div>
        ${display.choice !== null
          ? html`<button class=${display.choice.enabled ? 'key adjust choice' : 'key adjust choice off'}
              data-choice="" data-action=${display.choice.action}
              aria-disabled=${display.choice.enabled ? 'false' : 'true'}
              ...${tipOf({ text: display.choice.tip, alert: display.choice.tip_alert }, false)}
              onClick=${() => display.choice.enabled && call('keep_all_frames')}>${display.choice.label}</button>`
          : null}
        ${parameters.length === 0
          ? null
          : html`${hasRange
              ? html`<button class="key adjust use" data-use-current="" ...${tipOf({ text: S('web.range.use_current_about'), alert: false }, false)}
                  onClick=${useCurrent}>${S('web.range.use_current')}</button>`
              : null}
            <button class=${canAdjust ? 'key adjust' : 'key adjust off'} aria-label=${S('web.adjust.minus')} data-adjust="minus"
              aria-disabled=${canAdjust ? 'false' : 'true'}
              ...${tipOf(adjustTip(state.tips.controls.decrease), false)} onClick=${() => adjust(-1)}>−</button>
            <button class=${canAdjust ? 'key adjust' : 'key adjust off'} aria-label=${S('web.adjust.plus')} data-adjust="plus"
              aria-disabled=${canAdjust ? 'false' : 'true'}
              ...${tipOf(adjustTip(state.tips.controls.increase), false)} onClick=${() => adjust(1)}>+</button>`}
      </div>
    <//>`;
  }

  function FrameReadout({ state }) {
    const project = state.project;
    const readout = project === null ? null : project.readout;
    const shown = readout !== null && typeof readout.clock === 'string';
    const clock = shown ? readout.clock : '00:00:00';
    const live = shown && readout.clock_dim !== true;
    const shoot = readout !== null && typeof readout.shoot_value === 'string' ? readout.shoot_value : '--';
    const [hh, mm, ss] = clock.split(':');
    return html`<${Section} id="frame" label="FRAME" style=${{ gridColumn: 5, gridRow: 4 }}>
      <div class="scr frame">
        <span class="clock" data-clock="" data-live=${live ? 'true' : 'false'}>${hh}<span class="colon">:</span>${mm}<span class="colon">:</span>${ss}</span>
        <div class="readout">
          <span class="k">${S('web.readout.frame')}</span><span class="v" data-readout="frame">${readout === null ? '----' : readout.frame_value}</span>
          <span class="k">${S('web.readout.exposure')}</span><span class="v" data-readout="exposure">${readout === null ? '--' : readout.exposure_value}</span>
          <span class="k">${S('web.readout.shoot')}</span><span class="v" data-readout="shoot">${shoot}</span>
        </div>
      </div>
    <//>`;
  }

  // With a folder open previous, next, play and the rates work; the two keyframe keys follow
  // `project.keys` (the state says when each can be pressed).
  function Transport({ state }) {
    const tips = state.tips.transport;
    const project = state.project;
    const play = project === null ? null : project.play;
    const open = project !== null;
    const keys = open ? project.keys : { add: false, remove: false };
    const key = (id, tip, cls, content, enabled, pressed, onClick) => html`<button
      class=${'key ' + (enabled ? '' : 'off ') + cls + (pressed ? ' on' : '')} data-transport=${id}
      aria-disabled=${enabled ? 'false' : 'true'} aria-pressed=${pressed ? 'true' : 'false'} ...${tipOf(tip, false)}
      onClick=${() => enabled && onClick()}>${content}</button>`;
    const arrow = (path) => html`<svg width="16" height="16" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
      aria-hidden="true"><path d=${path}></path></svg>`;
    const playing = open && play.playing;
    return html`<${Section} id="transport" label="TRANSPORT" style=${{ gridColumn: 7, gridRow: 4 }}>
      <div class="transport">
        ${key('previous', tips.previous, '', arrow('M10 3.5 5.5 8 10 12.5'), open, false, () => call('step_frame', -1))}
        ${key('play', tips.play, 'wide', playing
          ? html`<svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect
              x="3.5" y="3" width="3" height="10" rx="0.6"></rect><rect x="9.5" y="3" width="3" height="10"
              rx="0.6"></rect></svg>${S('web.transport.pause')}`
          : html`<svg width="14" height="14" viewBox="0 0 16 16"
              fill="currentColor" aria-hidden="true"><path d="M4.8 2.8v10.4L13 8z"></path></svg>${S('web.transport.play')}`,
          open, playing, () => call('toggle_play'))}
        ${key('next', tips.next, '', arrow('M6 3.5 10.5 8 6 12.5'), open, false, () => call('step_frame', 1))}
        ${[24, 25, 30].map((n) =>
          key('fps-' + n, tips.speed, 'fps', n, open && play.can_set === true, open && play.fps === n, () => call('set_fps', n))
        )}
        <span class="lbl">fps</span>
        ${key('add_key', tips.add_key, 'wide', html`<svg width="10" height="10" viewBox="0 0 10 10"
          aria-hidden="true"><path d="M5 0.6 9.4 5 5 9.4 0.6 5z" fill="currentColor"></path></svg>${S('web.transport.add_key')}`, keys.add, false, () => call('add_key'))}
        ${key('remove_key', tips.remove_key, 'wide', html`<svg width="10" height="10" viewBox="0 0 10 10"
          aria-hidden="true"><path d="M5 1.2 8.8 5 5 8.8 1.2 5z" fill="none" stroke="currentColor"
          stroke-width="1"></path></svg>${S('web.transport.remove')}`, keys.remove, false, () => call('remove_key'))}
      </div>
    <//>`;
  }

  // The curves of the scope (UI-R4): colour, stroke width and dash of each, as in the design. The
  // paths are drawn in a 1000 x 100 box, so the data range is mapped to y here and nothing else.
  const CURVES = [
    ['raw', '#7f9d8a', 1, null],
    ['target', '#e6ffee', 1.5, 'target_dashed'],
    ['rendered', '#35d07f', 2, 'rendered_dashed'],
    ['deflick', '#6bb9ee', 1.5, null],
  ];
  const NO_COLOR = '#131915';

  function curvePath(values, lo, hi) {
    const n = values.length;
    let d = '';
    let pen = false;
    values.forEach((v, i) => {
      if (v === null) {
        pen = false;
        return;
      }
      const x = n === 1 ? 500 : (i / (n - 1)) * 1000;
      d += (pen ? 'L' : 'M') + x.toFixed(2) + ' ' + (100 - ((v - lo) / (hi - lo)) * 100).toFixed(2) + ' ';
      pen = true;
    });
    return d;
  }

  // The data decide the EV range, in whole EV; 0 to 12 only without any. A sequence often spans
  // less than 1 EV, far below 0, and would be a flat line on a fixed range.
  function evRange(scope) {
    let lo = Infinity;
    let hi = -Infinity;
    CURVES.forEach(([id]) =>
      scope[id].forEach((v) => {
        if (v !== null) {
          lo = Math.min(lo, Math.floor(v));
          hi = Math.max(hi, Math.ceil(v));
        }
      })
    );
    return lo > hi ? [0, 12] : [lo, Math.max(hi, lo + 1)];
  }

  const evText = (x) => String(Math.round(x * 10) / 10);
  // a shooting time on the scope's scale; with seconds when the labels would else repeat
  const clockText = (iso, seconds) => Number(iso.slice(11, 13)) + ':' + iso.slice(14, seconds ? 19 : 16);

  // consecutive rows as [first, last] runs
  function runs(rows) {
    const out = [];
    rows.forEach((row) => {
      const last = out[out.length - 1];
      if (last !== undefined && last[1] === row - 1) {
        last[1] = row;
      } else {
        out.push([row, row]);
      }
    });
    return out;
  }

  // `drag` is the frame under the pointer while the scope is being dragged (front-end transient
  // state, UI-R1); the App sends it with `set_frame` while it is dragged (one request at a time)
  // and once more on release.
  function Scope({ state, setDrag, trim }) {
    const tips = state.tips.legend;
    const project = state.project;
    const scope = project === null ? null : project.scope;
    const frames = project === null ? [] : project.table.frames;
    const n = scope === null ? 0 : scope.raw.length;
    // the hidden items belong to the open folder: another folder (or none) starts all shown
    const folder = project === null ? '' : project.footage;
    const [hiding, setHiding] = React.useState({ folder, items: {} });
    if (hiding.folder !== folder) {
      setHiding({ folder, items: {} });
    }
    const hidden = hiding.folder === folder ? hiding.items : {};
    const [hover, setHover] = React.useState(null);
    const dragging = React.useRef(false);
    const lastFrame = React.useRef(null);
    const seek = React.useRef(null);
    const [lo, hi] = React.useMemo(() => (n === 0 ? [0, 12] : evRange(scope)), [scope]);
    const paths = React.useMemo(
      () => (n === 0 ? {} : Object.fromEntries(CURVES.map(([id]) => [id, curvePath(scope[id], lo, hi)]))),
      [scope, lo, hi]
    );
    const ribbon = React.useMemo(() => {
      if (n === 0 || scope.color.every((c) => c === null)) {
        return NO_COLOR;
      }
      const stops = scope.color.map((c, i) => {
        const at = n === 1 ? 0 : (i / (n - 1)) * 100;
        return (c === null ? NO_COLOR : 'rgb(' + c.join(',') + ')') + ' ' + at.toFixed(3) + '%';
      });
      return 'linear-gradient(90deg, ' + stops.join(', ') + ')';
    }, [scope]);
    const at = (row) => (n <= 1 ? 0 : (row / (n - 1)) * 100);
    // the system took the pointer away: a trim drag is dropped, never saved (UI-R24 item 1)
    const cancel = (e) => {
      if (dragging.current === 'trim') {
        dragging.current = false;
        trim.cancel();
        return;
      }
      release(e);
    };
    const clip = project === null ? null : project.clip_range;
    const first = clip === null || n === 0 ? -1 : frames.findIndex((f) => f >= clip[0]);
    const lastFromEnd = clip === null || n === 0 ? -1 : [...frames].reverse().findIndex((f) => f <= clip[1]);
    const last = lastFromEnd < 0 ? -1 : n - 1 - lastFromEnd;
    const row = n === 0 ? -1 : frames.indexOf(project.frame);
    const rowAt = (e) => {
      const box = e.currentTarget.getBoundingClientRect();
      const fraction = Math.min(Math.max((e.clientX - box.left) / box.width, 0), 1);
      return Math.round(fraction * (n - 1));
    };
    const toggle = (id) => {
      if (project !== null) {
        setHiding({ folder, items: { ...hidden, [id]: !hidden[id] } });
      }
    };
    // UI-R24 item 1: the trim lines are at the ends of the clip range; a press within TRIM_REACH px
    // of one (on the screen, whatever the panel scale) drags that end, nearer one first, the in-point
    // on a tie. The ends of the drag stop at the limits (the range stays 2 frames or more).
    const canTrim = project !== null && state.range.can_edit && n > 0 && project.clip_range !== null;
    const endAt = (e) => {
      if (!canTrim || first < 0 || last < 0) {
        return null;
      }
      const box = e.currentTarget.getBoundingClientRect();
      const reach = TRIM_REACH * (box.width / e.currentTarget.offsetWidth);
      const near = (row) => Math.abs(e.clientX - (box.left + (at(row) / 100) * box.width));
      const [toIn, toOut] = [near(first), near(last)];
      if (Math.min(toIn, toOut) > reach) {
        return null;
      }
      return toIn <= toOut ? 'in' : 'out';
    };
    const begin = (end, e) => {
      seek.current.setPointerCapture(e.pointerId);
      dragging.current = 'trim';
      const [a, b] = project.clip_range;
      setHover(null);
      trim.start({ end, first: a, last: b, from: { first: a, last: b, frame: project.frame } });
    };
    const trimMove = (e) => {
      const t = trim.get();
      if (t === null) {
        return;
      }
      const frame = frames[rowAt(e)];
      const least = state.range.min_frames - 1;
      const next =
        t.end === 'in'
          ? { ...t, first: Math.max(Math.min(frame, t.last - least), frames[0]) }
          : { ...t, last: Math.min(Math.max(frame, t.first + least), frames[n - 1]) };
      if (next.first !== t.first || next.last !== t.last) {
        trim.move(next);
      }
    };
    const press = (e) => {
      if (n === 0 || e.button !== 0) {
        return;
      }
      const end = endAt(e);
      if (end !== null) {
        begin(end, e);
        return;
      }
      e.currentTarget.setPointerCapture(e.pointerId);
      dragging.current = true;
      lastFrame.current = frames[rowAt(e)];
      setHover(null);
      setDrag({ frame: lastFrame.current, released: false });
    };
    const move = (e) => {
      if (n === 0) {
        return;
      }
      if (dragging.current === 'trim') {
        trimMove(e);
        return;
      }
      const next = rowAt(e);
      if (!dragging.current) {
        setHover(next);
      } else if (frames[next] !== lastFrame.current) {
        lastFrame.current = frames[next];
        setDrag({ frame: lastFrame.current, released: false });
      }
    };
    const release = (e) => {
      if (!dragging.current) {
        return;
      }
      const trimming = dragging.current === 'trim';
      dragging.current = false;
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      if (trimming) {
        trim.end();
        return;
      }
      setDrag({ frame: lastFrame.current, released: true });
    };
    // up to 7 labels, one per frame at most (a short sequence has fewer frames than labels)
    const marks = [];
    for (let k = 0; n > 0 && k <= 6; k++) {
      const i = Math.round(((n - 1) * k) / 6);
      if (scope.time[i] !== null && !marks.includes(i)) {
        marks.push(i);
      }
    }
    const minutes = new Set(marks.map((i) => clockText(scope.time[i], false)));
    const ticks = marks.map((i) => [i, clockText(scope.time[i], minutes.size < marks.length)]);
    // how far the metering has come (a number once 10 frames are measured; older states lack it)
    const front = n > 0 && typeof scope.front === 'number' && scope.front < n ? scope.front : null;
    const shown = (id) => !hidden[id];
    const visibleCurves = n === 0 ? [] : CURVES.filter(([id]) => shown(id));
    // the table may have shrunk or gone since the pointer last moved
    const hovered = hover !== null && hover < n ? hover : null;
    const hoverLeft = hovered === null ? 0 : at(hovered);
    return html`<${Section} id="scope" label="SCOPE" style=${{ gridColumn: '1 / -1', gridRow: 6 }}>
      <div class="legend">
        ${LEGEND.map(
          ([id, cls, style]) => html`<button class="lbl" key=${id} data-legend=${id} ...${tipOf(tips[id], true)}
            data-hidden=${hidden[id] ? 'true' : 'false'} aria-pressed=${!hidden[id]}
            style=${{ opacity: hidden[id] ? 0.4 : 1 }} onClick=${() => toggle(id)}>
            <i class=${cls} style=${style}></i><b>${S('web.legend.' + id)}</b>
          </button>`
        )}
      </div>
      <div class="scr scope" data-scope="" data-empty=${n === 0 ? 'true' : 'false'}>
        <span class="axis" data-axis="top" style=${{ top: '8px' }}>${hi} EV</span>
        <span class="axis" data-axis="mid" style=${{ top: '62px' }}>${evText((hi + lo) / 2)}</span>
        <span class="axis" data-axis="bottom" style=${{ top: '116px' }}>${evText(lo)}</span>
        <div class="plot" data-plot="">
          ${first > 0
            ? html`<div class="hatch" data-hatch="left" style=${{ left: 0, width: at(first) + '%' }}></div>`
            : null}
          ${last >= 0 && last < n - 1
            ? html`<div class="hatch" data-hatch="right" style=${{ left: at(last) + '%', right: 0 }}></div>`
            : null}
          ${n === 0
            ? null
            : html`<svg class="curves" viewBox="0 0 1000 100" preserveAspectRatio="none" role="img"
                aria-label=${S('web.section.scope')}>
                ${visibleCurves.map(
                  ([id, color, width, dashed]) => html`<path key=${id} data-curve=${id} d=${paths[id]} fill="none"
                    stroke=${color} stroke-width=${width} vector-effect="non-scaling-stroke"
                    stroke-dasharray=${id === 'deflick' ? '1 3' : dashed !== null && scope[dashed] ? '5 4' : null}></path>`
                )}
              </svg>`}
          ${n > 0 && shown('keys')
            ? project.keyframe_frames.map((frame) => {
                const at_ = frames.indexOf(frame);
                const outside = state.range.keyframe_outside.includes(frame);
                return at_ < 0
                  ? null
                  : html`<button class="keymark" key=${frame} data-keyframe=${frame} data-outside=${outside ? 'true' : 'false'}
                      style=${{ left: at(at_) + '%' }}
                      aria-label=${S(outside ? 'web.scope.keyframe_outside' : 'web.scope.keyframe', { frame: String(frame).padStart(4, '0') })}
                      ...${tipOf(state.tips.controls.keyframe, true)}
                      onClick=${() => call('set_frame', frame)}><span></span></button>`;
              })
            : null}
          ${n > 0 && first >= 0 && last >= 0
            ? ['in', 'out'].map((end) => {
                const index = end === 'in' ? first : last;
                return html`<span class="trimline" key=${'line' + end} data-trim=${end}
                  style=${{ left: at(index) + '%' }}></span>`;
              })
            : null}
          ${canTrim && first >= 0 && last >= 0
            ? ['in', 'out'].map((end) => {
                const index = end === 'in' ? first : last;
                const text = S('web.range.grip.' + end, { frame: pad4(frames[index]) });
                return html`<div class="grip" key=${'grip' + end} data-grip=${end} style=${{ left: at(index) + '%' }}
                  ...${tipOf({ text, alert: false }, true)}
                  onPointerDown=${(e) => {
                    if (e.button === 0) {
                      e.preventDefault();
                      begin(end, e);
                    }
                  }}><span></span></div>`;
              })
            : null}
          ${n > 0
            ? scope.over.map((i) => html`<span class="overline" key=${i} data-over=${i}
                style=${{ left: at(i) + '%' }}></span>`)
            : null}
          ${front === null
            ? null
            : html`<span class="frontline" data-front-line="" style=${{ left: at(front) + '%' }}></span>
                <span class=${at(front) < 5 ? 'frontlbl after' : 'frontlbl'} data-front-label=""
                  style=${{ left: at(front) + '%' }}>${S('web.scope.metered_to')}</span>`}
          ${hovered !== null
            ? html`<span class="hoverline" data-hover-line="" style=${{ left: hoverLeft + '%' }}></span>
                <div class=${hoverLeft > 50 ? 'hovertip flip' : 'hovertip'} data-hover="" data-frame=${frames[hovered]}
                  style=${{ left: hoverLeft + '%' }}>
                  <span class="hf">${String(frames[hovered]).padStart(4, '0')}</span>
                  <span class="ht" data-hover-time="">${scope.time[hovered] === null ? '' : scope.time[hovered].slice(11, 19)}</span>
                  ${visibleCurves.map(
                    ([id, color]) => html`<span class="hv" key=${id} data-hover-curve=${id}>
                      <i style=${{ background: color }}></i>${S('web.legend.' + id)}
                      <b>${scope[id][hovered] === null ? '·' : scope[id][hovered].toFixed(2)}</b></span>`
                  )}
                </div>`
            : null}
          ${row >= 0
            ? html`<span class="playhead" data-playhead="" style=${{ left: at(row) + '%' }}></span>`
            : null}
        </div>
        <div class="ribbon" data-ribbon="" style=${{ background: ribbon }}>
          ${n > 0 && shown('suspect')
            ? runs(scope.suspect).map(
                ([a, b]) => html`<div class="stripes" key=${a} data-suspect=${a}
                  style=${{ left: at(Math.max(a - 0.5, 0)) + '%', width: ((b - a + 1) / Math.max(n - 1, 1)) * 100 + '%' }}></div>`
              )
            : null}
        </div>
        ${ticks.map(
          ([i, text]) => html`<span class=${i === n - 1 ? 'tick end' : 'tick'} key=${i} style=${{ left: 'calc(44px + (100% - 58px) * ' + (n <= 1 ? 0 : i / (n - 1)) + ')' }}>${text}</span>`
        )}
        <div class="seek" data-seek="" ref=${seek} onPointerDown=${press} onPointerMove=${move} onPointerUp=${release}
          onPointerCancel=${cancel} onPointerLeave=${() => setHover(null)}></div>
      </div>
    <//>`;
  }

  // The crop in the export dialog (#290): the picture the film is made from, the part the film keeps
  // (position.crop) inside an amber frame. Dragging anywhere on the picture moves the frame by as much
  // as the pointer moves. An invisible native range input has the focus and the keys (Home, End); the
  // arrow keys are handled here, so that Up and Left move the frame up or left.
  const CROP_BOX = [270, 180];
  function Crop({ position, locked }) {
    const crop = position.crop;
    const sides = crop !== null && crop.x1 - crop.x0 < 1;
    const grab = React.useRef(null);
    // A drag asks for positions faster than they are saved: one request at a time, then the newest.
    const asked = React.useRef({ sent: null, next: null });
    const pump = () => {
      const a = asked.current;
      if (a.sent === null && a.next !== null) {
        const value = a.next;
        a.next = null;
        if (value !== position.value) {
          a.sent = value;
          call('set_export_crop_position', value);
        }
      }
    };
    const move = (value) => {
      asked.current.next = Math.round(Math.max(0, Math.min(1, value)) * 100) / 100;
      pump();
    };
    React.useEffect(() => { // a new state came
      asked.current.sent = null;
      pump();
    });
    const newest = () => asked.current.next ?? asked.current.sent ?? position.value;
    const onKey = (e) => {
      const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
      if (step !== undefined) {
        e.preventDefault();
        move(newest() + step / 100);
      }
    };
    const onDown = (e) => {
      if (crop !== null && !locked && e.button === 0) {
        e.preventDefault();
        e.currentTarget.querySelector('input').focus({ focusVisible: false });
        e.currentTarget.setPointerCapture(e.pointerId);
        grab.current = { at: sides ? e.clientX : e.clientY, from: newest() };
      }
    };
    const onMove = (e) => {
      if (grab.current !== null && crop !== null) {
        const box = e.currentTarget.getBoundingClientRect();
        const free = sides ? box.width * (1 - crop.x1 + crop.x0) : box.height * (1 - crop.y1 + crop.y0);
        move(grab.current.from + ((sides ? e.clientX : e.clientY) - grab.current.at) / free);
      }
    };
    const onUp = () => {
      grab.current = null;
    };
    const width = position.image === null ? 0 : Math.min(CROP_BOX[0], CROP_BOX[1] * position.aspect);
    const height = position.image === null ? 0 : width / position.aspect;
    const pct = (v) => v * 100 + '%';
    return html`<div class="cropping">
      <div class="scr cropbox" style=${{ width: CROP_BOX[0] + 'px', height: CROP_BOX[1] + 'px' }}>
        ${position.image === null
          ? html`<span class="none wrap" data-crop-missing="">${position.missing}</span>`
          : html`<div class=${crop === null || locked ? 'picture' : 'picture live'} data-crop-picture=""
              onPointerDown=${onDown} onPointerMove=${onMove} onPointerUp=${onUp} onPointerCancel=${onUp}
              style=${{ width: width + 'px', height: height + 'px' }}>
              <img src=${position.image} alt=${S('web.monitor.image_alt')} draggable="false" />
              ${crop === null ? null : html`<input type="range" min="0" max="1" step="0.01" value=${position.value}
                  aria-label=${S('web.export.position')} aria-valuetext=${position.text} data-crop-position=${position.value}
                  disabled=${locked} onKeyDown=${onKey} onChange=${(e) => move(Number(e.target.value))} />
                <div class="keep" data-keep="" style=${{
                  left: pct(crop.x0), top: pct(crop.y0), width: pct(crop.x1 - crop.x0), height: pct(crop.y1 - crop.y0),
                }}></div>`}
            </div>`}
      </div>
      <div class="about">
        ${position.text === '' ? null : html`<span class="mono" data-crop-text="">${position.text}</span>`}
        <span class="wrap" data-crop-hint="">${position.hint}</span>
      </div>
    </div>`;
  }

  // The export dialog (EXP-R2): drawn only from project.export; every text, state and tip comes
  // from there. It lies over the whole panel behind a scrim; the workbench under it is inert.
  function ExportDialog({ state }) {
    const project = state.project;
    const dialog = project.export;
    const output = project.export_output;
    const tips = dialog.tips;
    const crf = dialog.crf;
    const fraction = crf.index / (crf.values.length - 1);
    const locked = dialog.locked;
    const choice = (kind, option, tip, setter, cls) => html`<button
      class=${(locked ? 'key off ' : option.selected ? 'key on ' : 'key ') + cls} key=${option.value} data-option=${kind}
      data-value=${option.value} aria-pressed=${option.selected} aria-disabled=${locked ? 'true' : 'false'}
      ...${tipOf(tip, false)} onClick=${() => !locked && call(setter, option.value)}>${option.label}</button>`;
    const result = dialog.result === null ? null : dialog.result.kind;
    return html`<${React.Fragment}><div class="scrim" data-scrim="" onClick=${() => !locked && call('close_export')}></div>
      <div class="plate export" role="dialog" aria-label=${S('web.section.export')} data-export="" tabindex="-1">
        <div class="head">
          <span class="lbl">${labelWith('EXPORT', S('web.section.export'))}</span><span class="grow"></span>
          <span class="mono caption" data-export-title="">${dialog.title}</span>
        </div>
        <div class="scr condition" data-tone=${dialog.condition.tone} data-condition="">
          <span class="title">${dialog.condition.title}</span>
          ${dialog.run === null
            ? null
            : html`<span class="progress"><span class="bar" data-bar=""><span
                  style=${{ width: (dialog.run.bar.percent === null ? 0 : dialog.run.bar.percent) + '%' }}></span></span>
                <span class="figure">${dialog.run.bar.text}</span></span>`}
          <span class=${result === 'done' ? 'wrap text elide' : 'wrap text'} data-condition-text="">${result === 'done' ? '\u200e' + dialog.condition.text + '\u200e' : dialog.condition.text}</span>
          ${result === 'failed' ? html`<${DiagnosticsKey} state=${state} />` : null}
        </div>
        <div class="settings">
          <span class="name">${S('web.export.size')}</span>
          <div class="opts">
            ${dialog.size.options.map((o) => choice('size', o, tips['size_' + o.value], 'set_export_size', 'mono'))}
            <span class="mono note" data-note="size">${dialog.size.text}</span>
          </div>
          <span class="name">${S('web.export.aspect')}</span>
          <div class="opts">
            ${dialog.aspect.options.map((o) => choice('aspect', o, tips['aspect_' + o.value], 'set_export_aspect', o.value === 'original' ? '' : 'mono'))}
          </div>
          <span class="name" style=${{ alignSelf: 'start', marginTop: '9px' }}>${S('web.export.position')}</span>
          <${Crop} position=${dialog.position} locked=${locked} />
          <span class="name">${S('web.export.fps')}</span>
          <div class="opts">
            ${dialog.fps.options.map((o) => choice('fps', o, tips['fps_' + o.value], 'set_export_fps', 'fps'))}
            <span class="mono note" data-note="fps">${dialog.fps.text}</span>
          </div>
          <span class="name">${S('web.export.quality')}</span>
          <div class="quality" ...${tipOf(tips.crf, false)}>
            <span class="mono end">${crf.low}</span>
            <div class=${locked ? 'groove8 off' : 'groove8'} data-groove="">
              <div class="fill" style=${{ width: fraction * 100 + '%' }}></div>
              <input type="range" min="0" max=${crf.values.length - 1} step="1" value=${crf.index}
                aria-label=${S('web.export.quality')} aria-valuetext=${crf.text} data-crf=${crf.value} disabled=${locked}
                onChange=${(e) => call('set_export_crf', crf.values[Number(e.target.value)])} />
              <div class="thumb" style=${{ left: fraction * 100 + '%' }}></div>
            </div>
            <span class="mono end">${crf.high}</span>
            <span class="mono figure" data-crf-text="">${crf.text}</span>
          </div>
          <span class="name">${S('web.export.engine')}</span>
          <div class="opts">
            ${dialog.engine.options.map((o) => choice('engine', o, tips['engine_' + o.value], 'set_export_engine', ''))}
          </div>
          <span class="name">${S('web.export.deflicker')}</span>
          <div class="opts center">
            <button class=${dialog.deflicker.enabled && !locked ? (dialog.deflicker.on ? 'key on' : 'key') : 'key off'}
              data-deflicker="" aria-pressed=${dialog.deflicker.on}
              aria-disabled=${dialog.deflicker.enabled && !locked ? 'false' : 'true'} ...${tipOf(tips.deflicker, false)}
              onClick=${() => dialog.deflicker.enabled && !locked && call('set_export_deflicker', !dialog.deflicker.on)}>${S('web.export.apply')}</button>
            ${dialog.deflicker.reason === '' ? null : html`<span class="reason" data-reason="deflicker">${dialog.deflicker.reason}</span>`}
          </div>
          <span class="name" style=${{ alignSelf: 'start', marginTop: '9px' }}>${S('web.export.output')}</span>
          <div class="output">
            <div class="opts">
              <div class="scr mono path" data-path="" ...${tipOf(tips.path, true)} data-allowed=${output.allowed ? 'true' : 'false'}>
                <span class="text" data-path-text="">${'‎' + output.path + '‎'}</span>
              </div>
              <button class=${locked ? 'key off' : 'key'} data-choose="" aria-disabled=${locked ? 'true' : 'false'}
                ...${tipOf(tips.choose, false)}
                onClick=${() => !locked && call('choose_export_output')}>${S('web.export.choose')}</button>
            </div>
            ${output.reason === null ? null : html`<span class="warn wrap" data-output-reason="">${output.reason}</span>`}
            ${dialog.replaces === null ? null : html`<span class="warn wrap" data-replaces="">${dialog.replaces}</span>`}
          </div>
        </div>
        ${dialog.clean === null || dialog.clean.kind !== 'offer' || dialog.clean.text === '' ? null
          : html`<span class="clean-reason" data-clean-reason="">${dialog.clean.text}</span>`}
        <div class="foot">
          <span class=${lang === 'en' ? 'mono format wrap' : 'mono format'} data-footer="">${dialog.footer}</span>
          ${dialog.clean === null ? null : dialog.clean.kind === 'offer'
            ? html`<button class=${dialog.clean.enabled ? 'key' : 'key off'} data-clean=""
                aria-disabled=${dialog.clean.enabled ? 'false' : 'true'} ...${tipOf(tips.clean, false)}
                onClick=${() => dialog.clean.enabled && call('clean_export_frames')}>${dialog.clean.label}</button>`
            : html`<span class="mono cleaned" data-cleaned="" ...${tipOf(tips.clean, false)}>${dialog.clean.text}</span>`}
          <button class=${dialog.cancel.enabled ? 'key' : 'key off'} data-cancel=""
            aria-disabled=${dialog.cancel.enabled ? 'false' : 'true'} ...${tipOf(tips.cancel, false)}
            onClick=${() => dialog.cancel.enabled && (dialog.cancel.step === null ? call(dialog.cancel.action) : call(dialog.cancel.action, dialog.cancel.step))}>${dialog.cancel.label}</button>
          <button class=${dialog.primary.enabled ? 'key go' : 'key off'} data-primary=""
            aria-disabled=${dialog.primary.enabled ? 'false' : 'true'} ...${tipOf({ text: tips.primary.text, alert: tips.primary.alert }, false)}
            onClick=${() => dialog.primary.enabled && call('start_export')}>${dialog.primary.label}</button>
        </div>
      </div><//>`;
  }

  // The files of the diagnostics package before it is saved (DIAG-R5), in the export dialog's plate.
  function DiagnosticsDialog({ dialog }) {
    return html`<${React.Fragment}><div class="scrim" data-scrim="" onClick=${() => call('close_diagnostics')}></div>
      <div class="plate export" role="dialog" aria-label=${S('web.section.diagnostics')} data-diagnostics="" tabindex="-1">
        <div class="head"><span class="lbl">${labelWith('DIAGNOSTICS', S('web.section.diagnostics'))}</span></div>
        <div class="scr condition" data-tone=${dialog.tone} data-condition="">
          <span class="title">${dialog.title}</span>
          <span class="wrap text" data-condition-text="">${dialog.text}</span>
        </div>
        <div class="scr mono files" data-files="">
          ${dialog.files.map((file) => html`<div key=${file.name}><span>${file.name}</span><span>${file.size}</span></div>`)}
        </div>
        <div class="foot">
          <span class="grow"></span>
          <button class="key" data-cancel="" onClick=${() => call('close_diagnostics')}>${S('web.close')}</button>
          <button class=${dialog.tone === 'ok' ? 'key' : 'key go'} data-primary=""
            onClick=${() => call('save_diagnostics')}>${S('web.diagnostics.save')}</button>
        </div>
      </div><//>`;
  }

  // The settings page, also the first-start guide (UI-R26): the plate of the export dialog, drawn
  // only from state.settings. Every text and state comes from there.
  function Settings({ state }) {
    const page = state.settings;
    return html`<${React.Fragment}><div class="scrim" data-scrim="" onClick=${() => call('close_settings')}></div>
      <div class="plate export setup" role="dialog" aria-label=${page.title} data-settings="" tabindex="-1">
        <div class="head"><span class="lbl">${labelWith(page.label, page.title)}</span></div>
        <div class="scr condition" data-tone=${page.condition.tone} data-condition="">
          <span class="title">${page.condition.title}</span>
          <span class="wrap text">${page.condition.text}</span>
        </div>
        <div class="settings">
          ${page.rows.map((row) => html`<${React.Fragment} key=${row.id}>
            <span class="name">${row.name}</span>
            <div class="setting" data-setting=${row.id}>
              <div class="scr mono paths">
                ${row.paths.length === 0
                  ? html`<span class="none">${row.none}</span>`
                  : row.paths.map((path) => html`<span class="text" ...${tipOf({ text: path, alert: false }, true)} key=${path}>${'\u200e' + path + '\u200e'}</span>`)}
              </div>
              <div class="keys2">
                <button class=${row.enabled ? 'key' : 'key off'} data-choose=${row.id}
                  aria-disabled=${row.enabled ? 'false' : 'true'}
                  onClick=${() => row.enabled && call('choose_setting', row.id)}>${row.choose}</button>
                ${row.id !== 'lightcraft' || page.download === null ? null
                  : html`<button class=${page.download.orange ? 'key go' : 'key'} data-download=""
                      onClick=${() => call('open_download_page')}>${page.download.label}</button>`}
              </div>
              <div class="notes">
                ${row.notes.map((note) => html`<span class="wrap note" data-alert=${note.alert ? 'true' : 'false'}
                  key=${note.text}>${note.text}</span>`)}
              </div>
            </div>
          <//>`)}
          ${[['language', 'set_language'], ['updates', 'set_update_check']].map(([id, slot]) => html`<${React.Fragment} key=${id}>
            <span class="name">${page[id].name}</span>
            <div class="opts center">
              ${page[id].options.map((o) => html`<button key=${o.value} ...${{ ['data-' + id]: o.value }}
                class=${(page[id].enabled ? 'key' : 'key off') + (o.selected ? ' on' : '')}
                aria-pressed=${o.selected} aria-disabled=${page[id].enabled ? 'false' : 'true'}
                onClick=${() => page[id].enabled && call(slot, o.value)}>${o.label}</button>`)}
              <span class="wrap reason" data-alert=${page[id].restart === true ? 'true' : 'false'}>${page[id].note}</span>
            </div>
          <//>`)}
        </div>
        <div class="foot">
          <button class=${page.search.enabled ? 'key' : 'key off'} data-search=""
            aria-disabled=${page.search.enabled ? 'false' : 'true'}
            onClick=${() => page.search.enabled && call('find_programs')}>${page.search.label}</button>
          <${DiagnosticsKey} state=${state} />
          <span class="grow"></span>
          <button class="key" data-close="" onClick=${() => call('close_settings')}>${page.close}</button>
          ${page.use === null ? null
            : html`<button class="key go" data-use="" onClick=${() => call('use_lightcraft')}>${page.use}</button>`}
        </div>
      </div><//>`;
  }

  // The dialog that is open: its element, the slot that closes it (null while it may not close) and
  // the element that gets the focus back.
  function dialogOf(state) {
    if (state === null) {
      return null;
    }
    if (state.diagnostics.dialog !== null) {
      return { box: '[data-diagnostics]', close: 'close_diagnostics', back: '[data-execute]' };
    }
    if (state.settings) {
      return { box: '[data-settings]', close: 'close_settings', back: '[data-settings-key]' };
    }
    if (state.project !== null && state.project.export.open) {
      return { box: '[data-export]', close: state.project.export.locked ? null : 'close_export', back: '[data-execute]' };
    }
    return null;
  }

  function Footer({ state }) {
    return html`<div class="footer">
      <span class="lbl" data-status=""><b>${state.status_line}</b></span>
      <span class="grow"></span>
      ${HINTS.map(([key, id]) => html`<span class="lbl" key=${key}>${key} <b>${S('web.hint.' + id)}</b></span>`)}
    </div>`;
  }

  function App() {
    const [current, setCurrent] = React.useState(null);
    const [selected, setSelected] = React.useState(1);
    const [param, setParam] = React.useState(0);
    // The step the state names when a folder loads (its focus node): taken once per token, never on a
    // tick; a refine token (the advice came late) yields to a step key pressed since the last load.
    const appliedFocus = React.useRef(null);
    const touched = React.useRef(false);
    // The frame under the pointer while the scope is dragged, until the state for it arrives.
    const [drag, setDrag] = React.useState(null);
    // The requests of a drag: `drag` the newest drag, `busy` while a set_frame waits for the state
    // after it, `release` that the released frame was sent,
    // `sent` and `got` the frame last requested and the frame the state after it held (a frame the
    // backend answers with another one, a clamp, is not asked again until the state changes).
    const sending = React.useRef({ drag: null, busy: false, release: false, sent: null, got: null });
    // The clip range while an end of it is dragged (UI-R24, UI-R1): `{end, first, last, from}`, `from`
    // the range and frame before the drag; `released` once the drag ended and its one save was sent
    // (it stays until the state holds that range). Nothing is sent while it is dragged but the frame.
    const [trim, setTrim] = React.useState(null);
    const trimRef = React.useRef(null);
    const layout = useLayout();
    const tip = useTips();
    const latest = React.useRef(null);
    latest.current = current;
    // Sends the newest dragged frame when no request is in flight and the state holds another one;
    // a released drag always sends its frame once, last.
    const pump = () => {
      const s = sending.current;
      const backend = latest.current;
      if (s.drag === null || s.busy || backend === null || backend.project === null) {
        return;
      }
      const same = s.sent === s.drag.frame && s.got === backend.project.frame;
      if (s.drag.released ? !s.release : s.drag.frame !== backend.project.frame && !same) {
        s.busy = true;
        s.sent = s.drag.frame;
        s.release = s.drag.released;
        call('set_frame', s.drag.frame);
      }
    };
    const dragTo = (d) => {
      const s = sending.current;
      if (latest.current === null || latest.current.project === null) {
        return;
      }
      if (s.drag === null || (s.drag.released && !d.released)) {
        s.release = false;
      }
      s.drag = d;
      setDrag(d);
      if (d.released) {
        // safety net: a released drag never outlives 500 ms, whatever states arrive
        setTimeout(() => {
          if (sending.current.drag === d) {
            sending.current.drag = null;
            sending.current.busy = false;
            setDrag(null);
          }
        }, 500);
      }
      pump();
    };
    const trimEnd = (t) => (t.end === 'in' ? t.first : t.last);
    const setTrimTo = (t) => {
      trimRef.current = t;
      setTrim(t);
    };
    const trimTools = {
      get: () => (trimRef.current !== null && !trimRef.current.released ? trimRef.current : null),
      start: (t) => {
        setTrimTo(t);
        dragTo({ frame: trimEnd(t), released: false });
      },
      move: (t) => {
        setTrimTo(t);
        dragTo({ frame: trimEnd(t), released: false });
      },
      // the pointer went up: the one save, then the page keeps the range until the state holds it
      end: () => {
        const t = trimRef.current;
        if (t === null || t.released) {
          return;
        }
        dragTo({ frame: trimEnd(t), released: true });
        if (t.first === t.from.first && t.last === t.from.last) {
          setTrimTo(null);
          return;
        }
        const done = { ...t, released: true };
        setTrimTo(done);
        call('set_clip_ends', t.first, t.last);
        setTimeout(() => {
          if (trimRef.current === done) {
            setTrimTo(null);
          }
        }, 500);
      },
      // Esc: back to the range and frame before the drag, nothing saved
      cancel: () => {
        const t = trimRef.current;
        if (t === null || t.released) {
          return false;
        }
        setTrimTo(null);
        dragTo({ frame: t.from.frame, released: true });
        return true;
      },
    };
    // Space plays or pauses, ArrowLeft/Right step one frame, 1 and 0 add and remove a key frame; not in a text control, not with
    // Ctrl/Alt/Meta, and Space on a button presses that button. A held Space toggles only once.
    React.useEffect(() => {
      const onKey = (e) => {
        const target = e.target;
        const typing = target.closest ? target.closest('input, textarea, select, [contenteditable]') : null;
        const shown = latest.current;
        const dialog = dialogOf(shown);
        if (dialog !== null) {
          // the dialog owns the keys: Esc closes, Tab stays inside, the rest goes to its controls
          if (e.key === 'Escape') {
            e.preventDefault();
            if (dialog.close !== null) {
              call(dialog.close);
            }
          } else if (e.key === 'Tab') {
            const box = document.querySelector(dialog.box);
            const items = Array.from(box.querySelectorAll('button, input')).filter((n) => !n.disabled);
            const at = items.indexOf(document.activeElement);
            const next = e.shiftKey ? (at <= 0 ? items.length - 1 : at - 1) : at < 0 || at === items.length - 1 ? 0 : at + 1;
            if (at < 0 || (e.shiftKey ? at === 0 : at === items.length - 1)) {
              e.preventDefault();
              items[next].focus();
            }
          }
          return;
        }
        if (e.key === 'Escape' && shown !== null && shown.project !== null && trimRef.current !== null) {
          if (trimTools.cancel()) {
            e.preventDefault();
          }
          return;
        }
        if (shown === null || shown.project === null || typing !== null || e.ctrlKey || e.altKey || e.metaKey) {
          return;
        }
        if (e.key === ' ') {
          if (target.closest && target.closest('button') !== null) {
            return;
          }
          e.preventDefault();
          if (!e.repeat) {
            call('toggle_play');
          }
        } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
          e.preventDefault();
          call('step_frame', e.key === 'ArrowLeft' ? -1 : 1);
        } else if (e.key === 'i' || e.key === 'I' || e.key === 'o' || e.key === 'O') {
          // I and O set the in-point and the out-point to the cursor frame, when the state allows it
          e.preventDefault();
          if (!e.repeat && trimRef.current === null && shown.range.can_edit) {
            call('set_range_from_cursor', e.key === 'i' || e.key === 'I' ? 'in' : 'out');
          }
        } else if (e.key === '1' || e.key === '0') {
          // 1 adds and 0 removes the key frame of the cursor frame, when the state allows it
          e.preventDefault();
          const add = e.key === '1';
          if (!e.repeat && (add ? shown.project.keys.add : shown.project.keys.remove)) {
            call(add ? 'add_key' : 'remove_key');
          }
        }
      };
      window.addEventListener('keydown', onKey, true);
      return () => window.removeEventListener('keydown', onKey, true);
    }, []);
    // A key pressed with the mouse does not keep the focus (a click has detail 0 when it came from
    // the keyboard, which keeps it): Space then plays instead of pressing that key again.
    React.useEffect(() => {
      const onClick = (e) => {
        const key = e.target.closest ? e.target.closest('button') : null;
        if (key !== null && e.detail > 0) {
          key.blur();
        }
      };
      document.addEventListener('click', onClick);
      return () => document.removeEventListener('click', onClick);
    }, []);
    React.useEffect(() => {
      apply = (next) => {
        const s = sending.current;
        // a released drag ends with the first state that holds the released frame (a tick or a
        // progress patch for another frame does not end it), at once when there is no folder or the
        // frame is not in the table
        const ends =
          s.drag !== null &&
          (next.project === null ||
            (s.drag.released &&
              (next.project.frame === s.drag.frame || !next.project.table.frames.includes(s.drag.frame))));
        const kept = trimRef.current;
        if (
          kept !== null &&
          kept.released &&
          (next.project === null ||
            (next.project.clip_range !== null &&
              next.project.clip_range[0] === kept.first &&
              next.project.clip_range[1] === kept.last))
        ) {
          trimRef.current = null;
          setTrim(null);
        }
        if (s.busy) {
          s.got = next.project === null ? null : next.project.frame;
        }
        s.busy = false;
        if (ends) {
          s.drag = null;
        }
        ReactDOM.flushSync(() => {
          if (ends) {
            setDrag(null);
          }
          setCurrent(next);
        });
        pump();
      };
      if (pending !== null) {
        apply(pending);
        pending = null;
      }
      return () => {
        apply = null;
      };
    }, []);
    // focus goes into the dialog when it opens and back to the key that opened it when it closes
    const dialog = dialogOf(current);
    const dialogOpen = dialog !== null;
    const box = dialogOpen ? dialog.box : null;
    const wasOpen = React.useRef(null);
    React.useEffect(() => {
      const selector = box ?? wasOpen.current;
      const target = selector === null ? null : document.querySelector(selector);
      if (target !== null) {
        target.focus();
      }
      wasOpen.current = dialogOpen ? dialog.back : null;
    }, [box]);
    const focus = current !== null && current.project !== null && typeof current.project.focus === 'object' && current.project.focus !== null ? current.project.focus : null;
    // token 0 is a state that did not come from a folder load: it never moves the selection
    const focusToken = focus !== null && typeof focus.token === 'number' && focus.token > 0 ? focus.token : null;
    React.useEffect(() => {
      if (focusToken === null || focusToken === appliedFocus.current) {
        return;
      }
      // a refine token continues the load whose token the page applied just before; a key pressed
      // since then is kept. The first token seen of a new load starts afresh.
      const continues = focus.refine === true && appliedFocus.current === focusToken - 1;
      appliedFocus.current = focusToken;
      if (continues && touched.current) {
        return;
      }
      touched.current = false;
      if (typeof focus.step === 'number') {
        setSelected(focus.step);
        setParam(0);
      }
    }, [focusToken]);
    if (current === null) {
      return null;
    }
    const noProject = current.project === null;
    const view =
      drag === null || noProject ? current : { ...current, project: { ...current.project, frame: drag.frame } };
    const shown = withTrim(view, trim);
    if (noProject && selected !== 1) {
      setSelected(1);
    }
    const scaledHeight = layout.height * layout.scale;
    const viewport = {
      width: '100%',
      height: '100vh',
      overflowX: layout.vw < 1280 ? 'auto' : 'hidden',
      overflowY: scaledHeight - layout.vh > 1 ? 'auto' : 'hidden',
    };
    return html`<div class="viewport rp" style=${viewport}>
      <div style=${{ position: 'relative', width: layout.width * layout.scale + 'px', height: scaledHeight + 'px' }}>
        <div class="panel" data-panel="" data-scale=${layout.scale}
          style=${{ width: layout.width + 'px', height: layout.height + 'px', transform: 'scale(' + layout.scale + ')' }}>
          <svg class="noise" aria-hidden="true">
            <filter id="pn"><feTurbulence type="fractalNoise" baseFrequency="1.1" numOctaves="2"
              stitchTiles="stitch"></feTurbulence><feColorMatrix
              values="0 0 0 0 0.45  0 0 0 0 0.45  0 0 0 0 0.45  0 0 0 0.5 0"></feColorMatrix></filter>
            <rect width="100%" height="100%" filter="url(#pn)"></rect>
          </svg>
          <div style=${{ display: 'contents' }} data-workbench="" inert=${dialogOpen ? '' : undefined}>
            <${TopBar} state=${shown} />
            <${Folders} state=${current} />
            <${Log} state=${shown} />
            <${Monitor} state=${current} />
            <div class="groove" style=${{ gridColumn: '3 / -1', gridRow: 3 }}></div>
            <${Program} state=${shown} selected=${selected} setSelected=${setSelected} param=${param} touched=${touched}
              setParam=${setParam} />
            <${FrameReadout} state=${shown} />
            <${Transport} state=${current} />
            <div class="groove" style=${{ gridRow: 5 }}></div>
            <${Scope} state=${shown} setDrag=${dragTo} trim=${trimTools} />
            <${Footer} state=${current} />
          </div>
          ${!dialogOpen ? null
            : box === '[data-diagnostics]' ? html`<${DiagnosticsDialog} dialog=${current.diagnostics.dialog} />`
            : box === '[data-settings]' ? html`<${Settings} state=${current} />`
            : html`<${ExportDialog} state=${current} />`}
        </div>
      </div>
      ${tip === null ? null : html`<${Tip} tip=${tip} />`}
    </div>`;
  }

  if (typeof QWebChannel !== 'undefined') {
    new QWebChannel(qt.webChannelTransport, (channel) => {
      bridge = channel.objects.bridge;
    });
  }

  // The patch of a progress tick or a played frame (lapse.ui_state.state_payload): {"s": value}
  // replaces, {"d": {key: node}} changes keys of an object, {"i": {index: item}} sets items of a
  // list and {"l": {index: node}} changes items of a list of objects.
  // What it does not change is the same object as before, so nothing big is drawn again.
  function merge(old, node) {
    if ('s' in node) {
      return node.s;
    }
    if ('d' in node) {
      const out = { ...old };
      Object.keys(node.d).forEach((key) => {
        out[key] = merge(old[key], node.d[key]);
      });
      return out;
    }
    if ('i' in node) {
      const items = old.slice();
      Object.keys(node.i).forEach((k) => {
        items[Number(k)] = node.i[k];
      });
      return items;
    }
    const items = old.slice();
    Object.keys(node.l).forEach((index) => {
      items[Number(index)] = merge(old[Number(index)], node.l[index]);
    });
    return items;
  }

  window.lapse = {
    setState(text) {
      let next = typeof text === 'string' ? JSON.parse(text) : text;
      let patched = false;
      if (next.patch !== undefined) {
        if (shown === null) {
          return;
        }
        next = merge(shown, next.patch);
        patched = true;
      }
      // the table and the scope are the same objects while their revision is (the cursor moves
      // without them changing), so the curves are not drawn again for every frame of a playback
      const old = shown;
      // (a patch shares what it did not change by itself, and may have changed them)
      if (!patched && old !== null && old.project !== null && next.project !== null && next.project.rev !== 0
          && old.project.rev === next.project.rev) {
        next.project.table = old.project.table;
        next.project.scope = old.project.scope;
      }
      shown = next;
      // a state without them (a hand-built one) keeps the words the page already has
      lang = next.lang || lang;
      strings = next.strings || strings;
      document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
      if (strings['web.title'] !== undefined) document.title = S('web.title');
      if (apply === null) {
        pending = next;
      } else {
        apply(next);
      }
    },
  };

  // the panel has no text selection, image drag or context menu; a text control keeps its own selection
  const textControl = (target) => {
    const node = target instanceof Element ? target : target && target.parentElement;
    return node ? node.closest('textarea, [contenteditable]:not([contenteditable=false]), input[type=text], input[type=search], input[type=number], input[type=email], input[type=url], input[type=tel], input[type=password], input:not([type])') !== null : false;
  };
  document.addEventListener('selectstart', (e) => {
    if (!textControl(e.target)) {
      e.preventDefault();
    }
  });
  document.addEventListener('dragstart', (e) => e.preventDefault());
  document.addEventListener('contextmenu', (e) => e.preventDefault());
  window.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'a' && !textControl(e.target)) {
      e.preventDefault();
    }
  }, true);

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
})();
