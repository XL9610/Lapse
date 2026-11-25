// The workbench shell (UI-R1, UI-R1a): one React state value, the whole JSON state from Python.
// Python calls window.lapse.setState(<JSON text>) after every change; nothing is computed here.
(function () {
  const html = htm.bind(React.createElement);
  let apply = null;
  let pending = null;

  function infoLine(project) {
    const parts = [project.name, project.footage];
    if (project.frame_count !== null) {
      let frames = project.frame_count + ' 帧';
      if (project.clip_range !== null) {
        frames += '（剪辑 ' + project.clip_range[0] + '–' + project.clip_range[1] + '）';
      }
      parts.push(frames);
    }
    return parts.join(' · ');
  }

  function Header({ project }) {
    if (project === null) {
      return html`<div class="head head-actions">
        <button class="pill pill-light">新建项目</button>
        <button class="pill pill-outline">打开项目</button>
      </div>`;
    }
    return html`<div class="head">
      <div class="title">${project.name}</div>
      <div class="info">${infoLine(project)}</div>
    </div>`;
  }

  function Step({ step }) {
    const title = step.name + ' · ' + step.state + (step.detail ? ' · ' + step.detail : '');
    const common = { 'data-step': step.step, 'data-state': step.state, title, 'aria-label': title };
    if (step.step === 7) {
      return html`<button class="export" ...${common}>${step.name}</button>`;
    }
    return html`<button class="step" ...${common}>
      <span class="dot">${step.step}</span>
      <span class="lbl">${step.name}</span>
      ${step.state === '已完成' ? null : html`<span class="chip">${step.state}</span>`}
      ${step.detail ? html`<span class="detail">${step.detail}</span>` : null}
    </button>`;
  }

  function App({ state }) {
    const [current, setCurrent] = React.useState(state);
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
    if (current === null) {
      return null;
    }
    return html`<div class="stage lg">
      <div class="photo"></div>
      <div class="bar glass">
        <${Header} project=${current.project} />
        <span class="rule"></span>
        <div class="steps">
          ${current.steps.map((step) => html`<${Step} key=${step.step} step=${step} />`)}
        </div>
      </div>
      <div class="side glass"></div>
      <div class="source clear"></div>
      <div class="band">
        <div class="clockrow"></div>
        <div class="strip">
          <div class="keys"></div>
          <div class="curve"></div>
          <div class="ribbon"></div>
          <div class="ticks"></div>
        </div>
        <div class="tasks"></div>
      </div>
    </div>`;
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

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} state=${null} />`);
})();
