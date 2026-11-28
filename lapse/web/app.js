// The control panel (UI-R1, UI-R1a): one React state value, the whole JSON state from Python.
// Python calls window.lapse.setState(<JSON text>) after every change; nothing is computed here
// except the panel scale (UI-R16) and which parameter the - / + keys change (UI-R1).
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

  // The project menu and the hover hint live in a layer on <body>, a sibling of #root, outside the
  // scaled panel, so no screen or key covers them (UI-R12).
  const layer = document.createElement('div');
  layer.className = 'layer';
  document.body.appendChild(layer);

  const SETTERS = {
    level_enabled: 'set_level_enabled',
    level_strength: 'set_level_strength',
    threshold: 'set_deflicker_threshold',
    radius: 'set_deflicker_radius',
    strength: 'set_deflicker_strength',
  };

  const COLUMNS = [
    ['index', '序号', ''],
    ['file', '文件名', ''],
    ['time', '时间', ''],
    ['shutter', '快门', ''],
    ['aperture', '光圈', ''],
    ['iso', 'ISO', ''],
    ['key', '◆', ''],
    ['raw', '亮度', 'r'],
    ['correction', '修正', 'r'],
    ['rendered', '渲染后', 'r'],
    ['score', '去闪', 'r'],
    ['flags', '标记', 'flag'],
  ];

  // id, text, the swatch class and its colour (the design's curve colours on the light panel)
  const LEGEND = [
    ['raw', '拍摄亮度', 'line', { borderTopColor: '#7f9d8a', borderTopWidth: '1px' }],
    ['target', '平滑目标', 'line', { borderTopColor: '#22221f', borderTopWidth: '3px' }],
    ['rendered', '渲染后', 'line', { borderTopColor: '#2f9e6a' }],
    ['deflick', '去闪后', 'dots', { borderTopColor: '#4a9bd4' }],
    ['keys', '关键帧', 'diamond', null],
    ['suspect', '乱帧', 'bar', null],
  ];

  const SOURCES = [
    ['browse', '浏览图'],
    ['visual', '视觉预览'],
    ['deflick', '去闪后'],
  ];

  const HINTS = [
    ['1', '加关键帧'],
    ['0', '移除'],
    ['SPACE', '播放'],
    ['← →', '逐帧'],
  ];

  function Chevron() {
    return html`<svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="#b9f0c9"
      stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M3 7.5 6 4.5 9 7.5"></path>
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
        <div class="plate" role="menu" aria-label="项目"
          style=${{ left: rect.left + 'px', top: rect.bottom + 8 + 'px' }}
          onMouseDown=${(e) => e.stopPropagation()}>
          <div class="pair">
            <button class="key mi" role="menuitem" onClick=${pick(() => call('new_project'))}>
              <span class="grow">新建项目…</span><span class="kbd">Ctrl N</span>
            </button>
            <button class="key mi" role="menuitem" onClick=${pick(() => call('open_project'))}>
              <span class="grow">打开项目…</span><span class="kbd">Ctrl O</span>
            </button>
          </div>
          <span class="lbl">RECENT <b>最近项目</b></span>
          <div class="recent">
            ${recent.length === 0
              ? html`<div class="emptyline">还没有最近项目</div>`
              : recent.map(
                  (entry) => html`<button class="entry" role="menuitem" key=${entry.path}
                    title=${entry.path} onClick=${pick(() => call('open_recent', entry.path))}>
                    <span class="ellipsis">${entry.name}</span>
                  </button>`
                )}
          </div>
        </div>
      </div>`,
      layer
    );
  }

  // One dark label in the layer, 500 ms after the pointer enters an element with data-tip
  // (UI-R12).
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
    // The state removed the target (drop the label) or re-worded it (the label follows its text).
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

  // UI-R16: the panel is drawn 1600 px wide at scale min(1, width / 1600), not below 0.8; a
  // narrower window scrolls. Wider and taller windows give the extra room to the screens.
  function readLayout() {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const scale = Math.max(0.8, Math.min(1, vw / 1600));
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

  function Section({ id, label, name, style, children }) {
    return html`<div class="section" data-section=${id} style=${style}>
      <span class="lbl">${label} <b>${name}</b></span>
      ${children}
    </div>`;
  }

  function Lamp({ color }) {
    return html`<span class="lamp" data-lamp=${color}></span>`;
  }

  function TopBar({ state, open, setOpen, anchor }) {
    const project = state.project;
    const tools = state.tools;
    return html`<div class="topbar">
      <span class="brand">LAPSE</span>
      ${project === null
        ? html`<div class="scr namescreen" data-empty="true" data-name="">
            <span class="name">没有项目</span>
          </div>`
        : html`<button class="scr namescreen" data-empty="false" data-name="" ref=${anchor}
            aria-haspopup="menu" aria-expanded=${open} onClick=${() => setOpen(!open)}>
            <span class="name">${project.name}</span>
            <span class="meta mono">${project.caption}</span>
            <${Chevron} />
          </button>`}
      <button class="key" data-action="new" onClick=${() => call('new_project')}>新建项目</button>
      <button class="key" data-action="open" onClick=${() => call('open_project')}>打开项目</button>
      <span class="grow"></span>
      ${['lightcraft', 'ffmpeg'].map(
        (id) => html`<span class="lbl tool" data-tool=${id} data-on=${tools[id].on ? 'true' : 'false'}
          data-tip=${tools[id].tip} key=${id}>
          <${Lamp} color=${tools[id].on ? 'green' : 'off'} />${tools[id].label}
        </span>`
      )}
    </div>`;
  }

  function Log({ state }) {
    const tips = state.tips.columns;
    return html`<${Section} id="log" label="LOG" name="每帧记录" style=${{ gridColumn: 1, gridRow: 2 }}>
      <div class="scr log">
        <div class="row head">
          ${COLUMNS.map(
            ([key, text, cls]) => html`<span class=${cls} data-tip=${tips[key]} key=${key}>${text}</span>`
          )}
        </div>
        ${state.project === null ? html`<div class="nodata">— 没有数据 —</div>` : null}
      </div>
    <//>`;
  }

  function Monitor({ state }) {
    const standby = state.project === null;
    return html`<${Section} id="monitor" label="MONITOR" name="监视器"
      style=${{ gridColumn: '3 / -1', gridRow: 2 }}>
      <div class="monitor">
        <div class="glass-screen">
          ${standby
            ? html`<div class="gridlines"></div>
                <div class="standby">
                  <span class="tag">STANDBY</span>
                  <span class="title">从一组照片开始</span>
                  <span class="hint">选一个装有 ARW 的文件夹，照片会显示在这块屏幕里</span>
                  <button class="key go" data-action="standby-new"
                    onClick=${() => call('new_project')}>选择照片文件夹…</button>
                </div>`
            : null}
          ${state.notice === null
            ? null
            : html`<div class="notice" role="alert">
                <${Lamp} color="amber" />
                <span class="text">${state.notice}</span>
                <button class="key close" aria-label="关闭" data-tip=${state.tips.controls.close_notice}
                  onClick=${() => call('dismiss_notice')}>关闭</button>
              </div>`}
          <div class="sheen"></div>
        </div>
      </div>
    <//>`;
  }

  function ProcessKey({ step, selected, onSelect }) {
    const dim = step.blocked !== null || step.state === '未配置';
    return html`<button class=${selected ? 'key step on' : 'key step'} data-step=${step.step}
      data-state=${step.state} data-blocked=${step.blocked === null ? '' : step.blocked}
      data-suggested=${step.suggested ? 'true' : 'false'} data-dim=${dim ? 'true' : 'false'}
      aria-pressed=${selected} data-tip=${step.tip} onClick=${() => onSelect(step.step)}>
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

  function Program({ state, selected, setSelected, param, setParam }) {
    const step = state.steps.find((s) => s.step === selected);
    const display = step.display;
    const execute = step.execute;
    const parameters = display.parameters;
    const index = Math.min(param, Math.max(parameters.length - 1, 0));
    const adjust = (direction) => {
      const p = parameters[index];
      const target = direction < 0 ? p.minus : p.plus;
      if (target !== p.value) {
        call(SETTERS[p.key], target);
      }
    };
    const run = () => {
      if (!execute.enabled) {
        return;
      }
      if (execute.action === 'cancel') {
        call('cancel_step', step.step);
      } else if (execute.action === 'new_project') {
        call('new_project');
      } else {
        call('run_step', step.step);
      }
    };
    const executeClass = execute.style === 'orange' ? 'key execute go' : execute.enabled ? 'key execute' : 'key execute off';
    return html`<${Section} id="program" label="PROGRAM" name="流程" style=${{ gridColumn: 1, gridRow: 4 }}>
      <div class="keys">
        ${state.steps.map(
          (s) => html`<${ProcessKey} key=${s.step} step=${s} selected=${s.step === selected}
            onSelect=${(n) => {
              setSelected(n);
              setParam(0);
            }} />`
        )}
        <button class=${executeClass} data-execute="" data-style=${execute.style}
          aria-disabled=${execute.enabled ? 'false' : 'true'} data-action=${execute.action === null ? '' : execute.action}
          data-tip=${execute.tip} onClick=${run}>
          <span class="label">${execute.label}</span>
          ${execute.sub === '' ? null : html`<span class="sub">${execute.sub}</span>`}
        </button>
      </div>
      <div class="stripline">
        <div class="scr strip" data-display=${step.step}>
          <span class="title">${display.title}</span>
          <span class="text" data-tone=${display.tone}>${display.text}</span>
          ${display.bar === null
            ? html`<span class="grow"></span>`
            : html`<span class="bar" data-bar=""><span
                  style=${{ width: (display.bar.percent === null ? 0 : display.bar.percent) + '%' }}></span></span>
                <span class="figure">${display.bar.text}</span>`}
          ${parameters.map(
            (p, i) => html`<button class="fld" key=${p.key} data-param=${p.key}
              aria-pressed=${i === index} onClick=${() => setParam(i)}>${p.label} ${p.text}</button>`
          )}
        </div>
        ${parameters.length === 0
          ? null
          : html`<button class="key adjust" aria-label="减小" data-adjust="minus"
              data-tip=${state.tips.controls.decrease} onClick=${() => adjust(-1)}>−</button>
            <button class="key adjust" aria-label="增大" data-adjust="plus"
              data-tip=${state.tips.controls.increase} onClick=${() => adjust(1)}>+</button>`}
      </div>
    <//>`;
  }

  function FrameReadout() {
    return html`<${Section} id="frame" label="FRAME" name="当前帧" style=${{ gridColumn: 3, gridRow: 4 }}>
      <div class="scr frame">
        <span class="clock" data-clock="">00<span class="colon">:</span>00<span class="colon">:</span>00</span>
        <div class="readout">
          <span class="k">帧</span><span class="v">----</span>
          <span class="k">曝光</span><span class="v">--</span>
        </div>
      </div>
    <//>`;
  }

  function Transport({ state }) {
    const tips = state.tips.transport;
    const key = (id, tip, cls, content) => html`<button class=${'key off ' + cls} data-transport=${id}
      aria-disabled="true" data-tip=${tip}>${content}</button>`;
    const arrow = (path) => html`<svg width="16" height="16" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"
      aria-hidden="true"><path d=${path}></path></svg>`;
    return html`<${Section} id="transport" label="TRANSPORT" name="播放" style=${{ gridColumn: 5, gridRow: 4 }}>
      <div class="transport">
        ${key('previous', tips.previous, '', arrow('M10 3.5 5.5 8 10 12.5'))}
        ${key('play', tips.play, 'wide', html`<svg width="14" height="14" viewBox="0 0 16 16"
          fill="currentColor" aria-hidden="true"><path d="M4.8 2.8v10.4L13 8z"></path></svg>播放`)}
        ${key('next', tips.next, '', arrow('M6 3.5 10.5 8 6 12.5'))}
        ${[24, 25, 30].map((n) => key('fps-' + n, tips.speed, 'fps', n))}
        <span class="lbl">fps</span>
        ${key('add_key', tips.add_key, 'wide', html`<svg width="10" height="10" viewBox="0 0 10 10"
          aria-hidden="true"><path d="M5 0.6 9.4 5 5 9.4 0.6 5z" fill="currentColor"></path></svg>加关键帧`)}
        ${key('remove_key', tips.remove_key, 'wide', html`<svg width="10" height="10" viewBox="0 0 10 10"
          aria-hidden="true"><path d="M5 1.2 8.8 5 5 8.8 1.2 5z" fill="none" stroke="currentColor"
          stroke-width="1"></path></svg>移除`)}
      </div>
    <//>`;
  }

  function Source({ state }) {
    return html`<${Section} id="source" label="SOURCE" name="画面来源" style=${{ gridColumn: 7, gridRow: 4 }}>
      <div class="sources">
        ${SOURCES.map(
          ([id, text]) => html`<button class="key off source" key=${id} data-source=${id}
            aria-disabled="true" data-tip=${state.tips.sources[id]}>
            <${Lamp} color="off" /><span class="grow">${text}</span>
          </button>`
        )}
      </div>
    <//>`;
  }

  function Scope({ state }) {
    const tips = state.tips.legend;
    return html`<${Section} id="scope" label="SCOPE" name="亮度曲线" style=${{ gridColumn: '1 / -1', gridRow: 6 }}>
      <div class="legend">
        ${LEGEND.map(
          ([id, text, cls, style]) => html`<span class="lbl" key=${id} data-legend=${id} data-tip=${tips[id]}>
            <i class=${cls} style=${style}></i><b>${text}</b>
          </span>`
        )}
      </div>
      <div class="scr scope">
        <span class="axis" style=${{ top: '8px' }}>12 EV</span>
        <span class="axis" style=${{ top: '62px' }}>6</span>
        <span class="axis" style=${{ top: '116px' }}>0</span>
        <div class="plot"></div>
        <div class="ribbon"></div>
      </div>
    <//>`;
  }

  function Footer({ state }) {
    return html`<div class="footer">
      <span class="lbl" data-status=""><b>${state.status_line}</b></span>
      <span class="grow"></span>
      ${HINTS.map(([key, text]) => html`<span class="lbl" key=${key}>${key} <b>${text}</b></span>`)}
    </div>`;
  }

  function App() {
    const [current, setCurrent] = React.useState(null);
    const [selected, setSelected] = React.useState(1);
    const [param, setParam] = React.useState(0);
    const [open, setOpen] = React.useState(false);
    const anchor = React.useRef(null);
    const layout = useLayout();
    const tip = useTips();
    React.useEffect(() => {
      apply = (next) => ReactDOM.flushSync(() => setCurrent(next));
      if (pending !== null) {
        apply(pending);
        pending = null;
      }
      return () => {
        apply = null;
      };
    }, []);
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
    if (current === null) {
      return null;
    }
    const noProject = current.project === null;
    if (noProject && (selected !== 1 || open)) {
      setSelected(1);
      setOpen(false);
    }
    const scaledHeight = layout.height * layout.scale;
    const viewport = {
      width: '100%',
      height: '100%',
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
          <${TopBar} state=${current} open=${open} setOpen=${setOpen} anchor=${anchor} />
          <${Log} state=${current} />
          <${Monitor} state=${current} />
          <div class="groove" style=${{ gridRow: 3 }}></div>
          <${Program} state=${current} selected=${selected} setSelected=${setSelected} param=${param}
            setParam=${setParam} />
          <${FrameReadout} />
          <${Transport} state=${current} />
          <${Source} state=${current} />
          <div class="groove" style=${{ gridRow: 5 }}></div>
          <${Scope} state=${current} />
          <${Footer} state=${current} />
        </div>
      </div>
      ${open && !noProject
        ? html`<${Menu} anchor=${anchor.current} recent=${current.recent} onClose=${() => setOpen(false)} />`
        : null}
      ${tip === null ? null : html`<${Tip} text=${tip.text} rect=${tip.rect} />`}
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
    setState(text) {
      const next = typeof text === 'string' ? JSON.parse(text) : text;
      if (apply === null) {
        pending = next;
      } else {
        apply(next);
      }
    },
  };

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
})();
