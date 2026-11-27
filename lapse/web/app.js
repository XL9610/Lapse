// The workbench shell (UI-R1, UI-R1a): one React state value, the whole JSON state from Python.
// Python calls window.lapse.setState(<JSON text>) after every change; nothing is computed here.
(function () {
  const html = htm.bind(React.createElement);
  let apply = null;
  let pending = null;

  let bridge = null;
  const call = (name, ...args) => {
    if (bridge !== null) {
      bridge[name](...args);
    }
  };

  // Menus and the notice live in a layer on <body>, a sibling of #root: never inside a glass
  // container, so no backdrop-filter layer can cover them (UI-R12).
  const layer = document.createElement('div');
  layer.className = 'lg layer';
  document.body.appendChild(layer);

  function Chevron() {
    return html`<svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor"
      stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M3 4.5 6 7.5 9 4.5"></path>
    </svg>`;
  }

  function Menu({ anchor, recent, onClose }) {
    const rect = anchor.getBoundingClientRect();
    const pick = (action) => () => {
      onClose();
      action();
    };
    return ReactDOM.createPortal(
      html`<div class="scrim" onMouseDown=${onClose}>
        <div class="glass menu" role="menu" aria-label="项目"
          style=${{ left: rect.left + 'px', top: rect.bottom + 8 + 'px' }}
          onMouseDown=${(e) => e.stopPropagation()}>
          <button class="mi" role="menuitem" onClick=${pick(() => call('new_project'))}>
            <span class="grow">新建项目…</span><kbd class="kc">Ctrl</kbd><kbd class="kc">N</kbd>
          </button>
          <button class="mi" role="menuitem" onClick=${pick(() => call('open_project'))}>
            <span class="grow">打开项目…</span><kbd class="kc">Ctrl</kbd><kbd class="kc">O</kbd>
          </button>
          <div class="sep"></div>
          <div class="mh">最近项目</div>
          ${recent.length === 0
            ? html`<div class="empty">还没有最近项目</div>`
            : recent.map(
                (entry) => html`<button class="mi" role="menuitem" key=${entry.path}
                  title=${entry.path} onClick=${pick(() => call('open_recent', entry.path))}>
                  <span class="grow ellipsis">${entry.name}</span>
                </button>`
              )}
        </div>
      </div>`,
      layer
    );
  }

  // One glass card in the layer, 500 ms after the pointer enters an element with data-tip
  // (UI-R12). Later tickets add a target by setting the attribute only.
  function Tip({ text, rect }) {
    const node = React.useRef(null);
    React.useLayoutEffect(() => {
      const box = node.current.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - box.width - 8));
      const top = rect.bottom + 6 + box.height > window.innerHeight ? rect.top - 6 - box.height : rect.bottom + 6;
      node.current.style.left = left + 'px';
      node.current.style.top = Math.max(8, top) + 'px';
    }, [text, rect]);
    return ReactDOM.createPortal(html`<div class="tip" role="tooltip" ref=${node}>${text}</div>`, layer);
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
              setTip({ text: next.getAttribute('data-tip'), rect: next.getBoundingClientRect() })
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
    // The state removed the target (drop the card) or re-labelled it (the card follows its text).
    React.useEffect(() => {
      if (target.current === null) {
        return;
      }
      if (!target.current.isConnected || !target.current.hasAttribute('data-tip')) {
        clearTimeout(timer.current);
        target.current = null;
        setTip(null);
      } else if (tip !== null && target.current.getAttribute('data-tip') !== tip.text) {
        setTip({ text: target.current.getAttribute('data-tip'), rect: target.current.getBoundingClientRect() });
      }
    });
    return tip;
  }

  function Notice({ text, beside, aside, tip }) {
    return ReactDOM.createPortal(
      html`<div class=${aside ? "glass notice aside" : beside ? "glass notice beside" : "glass notice"} role="alert">
        <span class="text">${text}</span>
        <button class="close" aria-label="关闭" data-tip=${tip} onClick=${() => call('dismiss_notice')}>
          <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor"
            stroke-width="1.5" stroke-linecap="round" aria-hidden="true">
            <path d="M3 3 9 9M9 3 3 9"></path>
          </svg>
        </button>
      </div>`,
      layer
    );
  }

  function Header({ project, recent }) {
    const [open, setOpen] = React.useState(false);
    const anchor = React.useRef(null);
    React.useEffect(() => {
      if (!open) {
        return undefined;
      }
      const onKey = (e) => {
        if (e.key === 'Escape') {
          setOpen(false);
        }
      };
      document.addEventListener('keydown', onKey);
      return () => document.removeEventListener('keydown', onKey);
    }, [open]);
    if (project === null) {
      return html`<div class="head head-actions">
        <button class="pb" data-action="open" title="打开一个项目文件夹（Ctrl+O）"
          onClick=${() => call('open_project')}>打开项目…</button>
        <button class="sb" data-action="new" title="从素材文件夹新建项目（Ctrl+N）"
          onClick=${() => call('new_project')}>新建项目…</button>
      </div>`;
    }
    return html`<div class="head">
      <button class="name" ref=${anchor} aria-haspopup="menu" aria-expanded=${open}
        onClick=${() => setOpen(!open)}>
        <span class="title">${project.name} <${Chevron} /></span>
        <span class="info">${project.caption}</span>
      </button>
      ${open
        ? html`<${Menu} anchor=${anchor.current} recent=${recent} onClose=${() => setOpen(false)} />`
        : null}
    </div>`;
  }

  function Step({ step, disabled, selected, onSelect }) {
    const title = step.name + ' · ' + step.state + (step.detail ? ' · ' + step.detail : '');
    const common = {
      'data-step': step.step,
      'data-state': step.state,
      'data-tip': step.tip,
      'aria-label': title,
    };
    if (step.step === 7) {
      return html`<button class="export" disabled=${disabled} ...${common}>${step.name}</button>`;
    }
    const state = step.state;
    const label =
      state === '运行中'
        ? step.progress === null ? '运行中' : step.progress + '%'
        : state === '过期' || state === '未配置'
          ? state + ' · ' + step.detail
          : state === '不需要' ? state : step.advice !== null ? step.advice.text : '';
    const dot =
      state === '运行中'
        ? html`<span class="dot" style=${{ '--p': (step.progress || 0) * 3.6 + 'deg' }}>
            <span class="disc">${step.step}</span></span>`
        : html`<span class="dot">${state === '已完成' ? '\u2713' : step.step}</span>`;
    return html`<button class="step" data-selected=${selected ? 'true' : 'false'}
      aria-pressed=${selected} onClick=${() => onSelect(step.step)} ...${common}>
      ${dot}
      <span class="lbl">${step.name}</span>
      ${label === '' ? null : html`<span class=${step.advice !== null ? 'tag advice' : 'tag'}>${label}</span>`}
    </button>`;
  }

  // A card control (UI-R8, UI-R9). A slider keeps its in-between value here while it is dragged
  // (the transient-state allowance of UI-R1, as the timeline in UI-R18) and calls Python once on
  // the native change event (release, or each keyboard step); a state pushed meanwhile leaves the
  // dragged value alone, and once sent the shown value is the state's again, so a refused value
  // snaps back.
  const SETTERS = {
    level_enabled: 'set_level_enabled',
    level_strength: 'set_level_strength',
    threshold: 'set_deflicker_threshold',
    radius: 'set_deflicker_radius',
    strength: 'set_deflicker_strength',
  };

  function Control({ control, tip }) {
    const [drag, setDrag] = React.useState(null);
    const input = React.useRef(null);
    const latest = React.useRef(null);
    const send = (value) => {
      setDrag(null);
      call(SETTERS[control.key], value);
    };
    latest.current = send;
    React.useEffect(() => {
      const element = input.current;
      const onChange = (e) => latest.current(Number(e.target.value));
      if (element === null) {
        return undefined;
      }
      element.addEventListener('change', onChange);
      return () => element.removeEventListener('change', onChange);
    }, []);
    if (control.kind === 'switch') {
      return html`<label class="ctl ctl-switch" data-control=${control.key} data-tip=${tip}
        data-disabled=${control.disabled ? 'true' : 'false'}>
        ${control.label}
        <input type="checkbox" checked=${control.value} disabled=${control.disabled}
          onChange=${(e) => send(e.target.checked)} />
      </label>`;
    }
    const shown = drag === null ? control.value : drag;
    const text =
      drag === null ? control.text
        : control.key === 'radius' ? drag + ' 帧'
          : control.key === 'threshold' ? drag.toFixed(3) : drag + '%';
    return html`<label class="ctl ctl-slider" data-control=${control.key} data-tip=${tip}
      data-disabled=${control.disabled ? 'true' : 'false'}>
      <span class="ctl-line">${control.label}
        <span class="ctl-value">${text}</span></span>
      <input type="range" ref=${input} min=${control.min} max=${control.max} step=${control.step}
        value=${shown} disabled=${control.disabled}
        onInput=${(e) => setDrag(Number(e.target.value))} />
    </label>`;
  }

  // The selected step's card (UI-R15): everything comes from step.card, the button only asks Python.
  function Card({ step, serial }) {
    const card = step.card;
    const button = card.button;
    return html`<div class="glass card" data-card=${step.step}>
      <div class="card-head">
        <span class="card-title">${card.title}</span>
        <span class="card-chip" data-state=${step.state}
          data-advice=${step.advice !== null ? 'true' : 'false'}>${card.status}</span>
      </div>
      ${card.facts.length === 0
        ? null
        : html`<div class="card-facts">
            ${card.facts.map(
              (fact, i) => html`<span class=${fact.muted ? 'wrap muted' : 'wrap'} key=${i}>${fact.text}</span>`
            )}
          </div>`}
      ${card.controls.map(
        (control) => html`<${Control} key=${control.key} control=${control} tip=${card.lock_tip} />`
      )}
      ${card.note === '' ? null : html`<span class="wrap muted note">${card.note}</span>`}
      ${card.missing.length === 0
        ? null
        : html`<div class="card-facts">
            ${card.missing.map((name) => html`<span class="wrap var" key=${name}>${name}</span>`)}
          </div>`}
      ${button === null
        ? null
        : html`<button class=${button.style === 'outline' ? 'sb card-button' : 'pb card-button'}
            data-action=${button.action}
            onClick=${() => call(button.action === 'cancel' ? 'cancel_step' : 'run_step', step.step)}>
            ${button.label}
          </button>`}
    </div>`;
  }

  function StalePill({ pill }) {
    return html`<button class="pill" data-step=${pill.step} data-tip="点击重跑，和卡片里的「重跑」一样"
      onClick=${() => call('run_step', pill.step)}>
      ${pill.text}
      <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor"
        stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M2.5 6a3.5 3.5 0 0 1 6-2.5M9.5 6a3.5 3.5 0 0 1-6 2.5"></path>
        <path d="M8.5 1.5v2h-2M3.5 10.5v-2h2"></path>
      </svg>
    </button>`;
  }

  // The timeline (UI-R18): the frame being dragged is transient state here; the backend is called
  // once, on release, and only when the frame differs from the state's. Never waits on images.
  function Timeline({ project, frame, onDrag, onHold }) {
    const surface = React.useRef(null);
    const drag = React.useRef(null);
    const [hover, setHover] = React.useState(null);
    const last = project.frame_count === null ? 0 : Math.max(project.frame_count - 1, 0);
    const at = (e) => {
      const box = surface.current.getBoundingClientRect();
      const ratio = box.width > 0 ? (e.clientX - box.left) / box.width : 0;
      return Math.round(Math.min(Math.max(ratio, 0), 1) * last);
    };
    const left = (n) => (last === 0 ? 0 : (n / last) * 100) + '%';
    const down = (e) => {
      if (last === 0 || e.button > 0) {
        return;
      }
      try {
        surface.current.setPointerCapture(e.pointerId);
      } catch (error) {
        // a pointer the engine does not track (a synthetic event) cannot be captured
      }
      drag.current = at(e);
      ReactDOM.flushSync(() => onDrag(drag.current));
    };
    const move = (e) => {
      setHover(at(e));
      if (drag.current !== null) {
        drag.current = at(e);
        ReactDOM.flushSync(() => onDrag(drag.current));
      }
    };
    const end = (e) => {
      if (drag.current === null) {
        return;
      }
      const final = e.type === 'pointercancel' ? project.frame : drag.current;
      drag.current = null;
      if (final === project.frame) {
        ReactDOM.flushSync(() => onDrag(null));
        return;
      }
      // the released frame stays on screen until the state that carries it is pushed
      onHold();
      call('set_frame', final);
    };
    return html`<div class="strip">
      <div class="keys">
        ${project.keyframe_frames.map(
          (k) => html`<button class="km" key=${k} style=${{ left: left(k) }}
            aria-label=${'关键帧 ' + String(k).padStart(4, '0')} onClick=${() => call('set_frame', k)}>
            <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true">
              <path d="M5 0.6 9.4 5 5 9.4 0.6 5z" fill="currentColor"></path>
            </svg>
          </button>`
        )}
      </div>
      <div class="curve"></div>
      <div class="ribbon"></div>
      <div class="ticks"></div>
      <button class="seek" ref=${surface} data-dragging=${drag.current !== null}
        aria-label="在时间线上定位帧（按住可拖动）" onPointerDown=${down} onPointerMove=${move}
        onPointerUp=${end} onPointerCancel=${end} onPointerLeave=${() => setHover(null)}>
        ${hover === null ? null : html`<span class="ghost" style=${{ left: left(hover) }}></span>`}
        <span class="grab" style=${{ left: left(frame) }}><span class="ph"></span></span>
      </button>
    </div>`;
  }

  // The visible rows of the table (UI-R17): the rows in the scroll window plus an overscan each side.
  const ROW_HEIGHT = 24;
  const OVERSCAN = 8;
  function tableWindow(scrollTop, viewHeight, rows) {
    const first = Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN;
    const last = Math.ceil((scrollTop + viewHeight) / ROW_HEIGHT) + OVERSCAN;
    return { start: Math.min(Math.max(first, 0), rows), end: Math.min(Math.max(last, 0), rows) };
  }

  // The row of an absolute frame number (the frames are ascending), or -1.
  function rowOf(frames, frame) {
    let low = 0;
    let high = frames.length - 1;
    while (low <= high) {
      const mid = (low + high) >> 1;
      if (frames[mid] === frame) {
        return mid;
      }
      if (frames[mid] < frame) {
        low = mid + 1;
      } else {
        high = mid - 1;
      }
    }
    return -1;
  }

  function Row({ table, i, selected }) {
    const mark = table.marks[i];
    const cell = (key) => {
      const text = table.cells[key][i];
      return html`<span role="cell" data-col=${key} class=${text === null ? 'nil' : null}>${text === null ? '—' : text}</span>`;
    };
    return html`<button class="tbl-row" role="row" data-frame=${table.frames[i]}
      data-selected=${selected ? 'true' : 'false'} style=${{ top: i * ROW_HEIGHT + 'px' }}
      onClick=${() => call('set_frame', table.frames[i])}>
      ${cell('index')}${cell('file')}${cell('time')}${cell('shutter')}${cell('aperture')}${cell('iso')}${cell('key')}
      ${cell('raw')}${cell('correction')}${cell('rendered')}
      <span role="cell" data-col="score"
        class=${table.over.includes(i) ? 'over' : table.cells.score[i] === null ? 'nil' : null}>${table.cells.score[i] === null ? '—' : table.cells.score[i]}</span>
      <span role="cell" data-col="flags"
        class=${mark.includes('疑似乱帧') || mark.includes('断档') ? 'hot' : null}>${mark.join('、')}</span>
    </button>`;
  }

  // The per-frame table (UI-R3, UI-R17): a native scroller of rows * 24 px with only the rows in
  // view in the DOM. It follows `frame`; a manual scroll pauses that until the frame changes or
  // the button is pressed. Only the user's own input (wheel, scrollbar drag, keys, touch) pauses it:
  // a scroll the program or the browser makes (clamping when the table gets shorter) does not.
  const INTENT_MS = 300;
  function Table({ project, frame, tips }) {
    const table = project.table;
    const scroller = React.useRef(null);
    const intent = React.useRef(0);
    const paused = React.useRef(false);
    const seen = React.useRef(null);
    const [pausedShown, setPausedShown] = React.useState(false);
    const [scrollTop, setScrollTop] = React.useState(0);
    const [viewHeight, setViewHeight] = React.useState(504);
    const pause = (value) => {
      paused.current = value;
      setPausedShown(value);
    };
    const follow = () => {
      const element = scroller.current;
      const row = rowOf(table.frames, frame);
      if (element === null || row < 0) {
        return;
      }
      const top = row * ROW_HEIGHT;
      const height = element.clientHeight;
      let next = element.scrollTop;
      if (top < next) {
        next = top;
      } else if (top + ROW_HEIGHT > next + height) {
        next = top + ROW_HEIGHT - height;
      }
      if (next !== element.scrollTop) {
        element.scrollTop = next;
        intent.current = 0;
      }
      setScrollTop(element.scrollTop);
    };
    React.useLayoutEffect(() => {
      const element = scroller.current;
      setViewHeight(element.clientHeight);
      if (typeof ResizeObserver === 'undefined') {
        return undefined;
      }
      const observer = new ResizeObserver(() => setViewHeight(element.clientHeight));
      observer.observe(element);
      return () => observer.disconnect();
    }, []);
    React.useLayoutEffect(() => {
      if (seen.current !== frame) {
        seen.current = frame;
        pause(false);
      }
      if (!paused.current) {
        follow();
      }
    }, [frame, table.rows, table.frames[0], table.frames[table.rows - 1], viewHeight]);
    // The user's input arms `intent`; the scroll events it causes (they come later) pause the follow.
    const arm = () => {
      intent.current = Date.now() + INTENT_MS;
    };
    const onPointerDown = (e) => {
      if (e.target === e.currentTarget) {
        intent.current = Infinity;
        const release = () => {
          document.removeEventListener('pointerup', release, true);
          document.removeEventListener('pointercancel', release, true);
          arm();
        };
        document.addEventListener('pointerup', release, true);
        document.addEventListener('pointercancel', release, true);
      }
    };
    const onScroll = (e) => {
      const top = e.currentTarget.scrollTop;
      if (Date.now() < intent.current) {
        pause(true);
      }
      ReactDOM.flushSync(() => setScrollTop(top));
    };
    const back = () => {
      pause(false);
      follow();
    };
    const { start, end } = tableWindow(scrollTop, viewHeight, table.rows);
    const rows = [];
    for (let i = start; i < end; i++) {
      rows.push(html`<${Row} key=${table.frames[i]} table=${table} i=${i} selected=${table.frames[i] === frame} />`);
    }
    return html`<div class="side glass" role="table" aria-label="每帧数据">
      <div class="tbl-head">
        <span class="tbl-title">每帧</span>
        <span class="tbl-fill"></span>
        ${pausedShown
          ? html`<button class="tbl-back" data-tip="表格回到当前帧并继续跟随播放" onClick=${back}>回到当前帧</button>`
          : null}
        <span class="tbl-count">${project.keyframe_frames.length} 个关键帧</span>
      </div>
      <div class="tbl-cols" role="row">
        ${table.columns.map(
          (column) => html`<span role="columnheader" key=${column.key} data-col=${column.key}
            data-tip=${tips.columns[column.key]}>${column.name}</span>`
        )}
      </div>
      <div class="tbl-scroll" ref=${scroller} onScroll=${onScroll}
        onWheel=${arm} onKeyDown=${arm} onTouchMove=${arm} onPointerDown=${onPointerDown}>
        <div class="tbl-space" style=${{ height: table.rows * ROW_HEIGHT + 'px' }}>${rows}</div>
      </div>
    </div>`;
  }

  function App({ state }) {
    const [current, setCurrent] = React.useState(state);
    const [selected, setSelected] = React.useState(1);
    const [serial, setSerial] = React.useState(0);
    const [dragFrame, setDragFrame] = React.useState(null);
    const held = React.useRef(null);
    const tip = useTips();
    React.useEffect(() => {
      apply = (next) =>
        ReactDOM.flushSync(() => {
          const hold = held.current;
          if (
            hold !== null &&
            (next.project === null || next.project.name !== hold.name || next.project.frame !== hold.from)
          ) {
            held.current = null;
            setDragFrame(null);
          }
          setCurrent(next);
          setSerial((n) => n + 1);
        });
      if (pending !== null) {
        apply(pending);
        pending = null;
      }
      return () => {
        apply = null;
      };
    }, []);
    if (current === null) {
      return null;
    }
    const noProject = current.project === null;
    if (noProject && selected !== 1) {
      setSelected(1);
    }
    const shown = noProject ? undefined : current.steps.find((step) => step.step === selected);
    const steps = noProject ? current.steps.filter((step) => step.step === 7) : current.steps;
    const frame = noProject ? 0 : dragFrame === null ? current.project.frame : dragFrame;
    return html`<div class="stage lg" data-frame=${frame}>
      ${noProject
        ? html`<div class="scene" data-scene="" aria-hidden="true">
            <div class="sc-bloom"></div>
            <div class="sc-sun"></div>
            <div class="sc-far"></div>
            <div class="sc-mountain"></div>
            <div class="sc-haze"></div>
            <div class="sc-ridge"></div>
            <div class="sc-sea"></div>
            <div class="sc-glint"></div>
            <svg class="sc-grain">
              <filter id="scene-grain"><feTurbulence type="fractalNoise" baseFrequency="0.9"
                numOctaves="2" stitchTiles="stitch"></feTurbulence><feColorMatrix
                values="0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0.6 0"></feColorMatrix></filter>
              <rect width="100%" height="100%" filter="url(#scene-grain)"></rect>
            </svg>
            <div class="sc-vignette"></div>
          </div>`
        : null}
      <div class="photo">
        ${noProject ? null : html`<div class="nopreview">未生成</div>`}
      </div>
      ${noProject
        ? html`<div class="none">
            <div class="none-title">没有打开的项目</div>
            <div class="none-hint">打开或新建一个项目开始 · <kbd class="kc">Ctrl</kbd>
              <kbd class="kc">O</kbd> 打开 · <kbd class="kc">Ctrl</kbd> <kbd class="kc">N</kbd> 新建</div>
          </div>`
        : null}
      <div class="bar glass">
        <${Header} project=${current.project} recent=${current.recent} />
        <span class="rule"></span>
        <div class="steps">
          ${steps.map(
            (step) => html`<${Step} key=${step.step} step=${step} disabled=${noProject}
              selected=${step.step === selected} onSelect=${setSelected} />`
          )}
        </div>
      </div>
      ${current.notice === null ? null : html`<${Notice} text=${current.notice} beside=${!noProject}
        aside=${shown !== undefined && !!shown.card}
        tip=${current.tips.controls.close_notice} />`}
      ${tip === null ? null : html`<${Tip} text=${tip.text} rect=${tip.rect} />`}
      ${noProject
        ? null
        : html`<${Table} project=${current.project} frame=${frame} tips=${current.tips} />
        ${current.stale_pill ? html`<${StalePill} pill=${current.stale_pill} />` : null}
        ${shown === undefined || !shown.card ? null : html`<${Card} step=${shown} serial=${serial} />`}
        <div class="band">
          <div class="clockrow"><span class="frameno">${String(frame).padStart(4, '0')}</span></div>
          <${Timeline} project=${current.project} frame=${frame} onDrag=${(n) => {
          held.current = null;
          setDragFrame(n);
        }} onHold=${() => {
          held.current = { name: current.project.name, from: current.project.frame };
        }} />
          <div class="tasks"></div>
        </div>`}
    </div>`;
  }

  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && !e.altKey && !e.shiftKey && (e.key.toLowerCase() === 'n' || e.key.toLowerCase() === 'o')) {
      e.preventDefault();
      call(e.key.toLowerCase() === 'n' ? 'new_project' : 'open_project');
    }
  });

  if (typeof QWebChannel !== 'undefined') {
    new QWebChannel(qt.webChannelTransport, (channel) => {
      bridge = channel.objects.bridge;
    });
  }

  window.lapse = {
    tableWindow,
    setState(text) {
      const next = typeof text === 'string' ? JSON.parse(text) : text;
      if (apply === null) {
        pending = next;
      } else {
        apply(next);
      }
    },
  };

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} state=${null} />`);
})();
