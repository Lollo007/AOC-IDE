'use strict';

const MONACO_BASE = 'https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min';

// ------------------------------------------------------------------ helpers

const $ = (sel, root = document) => root.querySelector(sel);

function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'dataset') Object.assign(e.dataset, v);
    else if (k === 'value') e.value = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c instanceof Node ? c : String(c));
  }
  return e;
}

const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem('aoc.' + key); return v === null ? fallback : JSON.parse(v); }
    catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem('aoc.' + key, JSON.stringify(value)); } catch { /* ignore */ } },
};

function errorText(data) {
  if (!data) return '';
  if (typeof data === 'string') return data.slice(0, 300);
  if (data.error) return data.error;
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map(d => d.msg).join('; ');
  return '';
}

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  const isJson = (res.headers.get('content-type') || '').includes('application/json');
  const data = isJson ? await res.json() : await res.text();
  if (!res.ok) throw new Error(errorText(data) || `${res.status} ${res.statusText}`);
  return data;
}

let toastTimer;
function toast(message, kind = 'info') {
  const t = $('#toast');
  t.textContent = message;
  t.className = `show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ''; }, kind === 'error' ? 7000 : 3500);
}

function fmtMs(ms) {
  if (ms === undefined || ms === null) return '';
  if (ms < 1) return `${Math.round(ms * 1000)} µs`;
  if (ms < 1000) return `${ms.toFixed(1)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

function fmtCountdown(sec) {
  const pad = n => String(n).padStart(2, '0');
  const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600);
  const m = Math.floor(sec % 3600 / 60), s = Math.floor(sec % 60);
  return (d ? `${d}d ` : '') + `${pad(h)}:${pad(m)}:${pad(s)}`;
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast('Copied', 'good'); }
  catch { toast('Copy failed', 'error'); }
}

// ------------------------------------------------------------------ state

const S = {
  meta: null,
  year: null,
  day: null,
  lang: store.get('lang', 'python'),
  editor: null,
  model: null,
  path: null,
  dirty: false,
  saveTimer: null,
  lintTimer: null,
  testsTimer: null,
  testsPending: false,
  calendar: null,
  puzzle: null,
  tests: [],
  input: null,
  run: null,
  seq: 0,
  tab: store.get('tab', 'puzzle'),
};

const langInfo = () => S.meta.languages.find(l => l.id === S.lang) || S.meta.languages[0];
const sameDay = (year, day) => S.year === year && S.day === day;

// ------------------------------------------------------------------ boot

window.MonacoEnvironment = {
  getWorkerUrl() {
    const src = `self.MonacoEnvironment={baseUrl:'${MONACO_BASE}/'};importScripts('${MONACO_BASE}/vs/base/worker/workerMain.js');`;
    return `data:text/javascript;charset=utf-8,${encodeURIComponent(src)}`;
  },
};

if (typeof require === 'undefined') {
  document.getElementById('editor').textContent = 'Could not load the Monaco editor from cdn.jsdelivr.net - check your internet connection and reload.';
} else {
  require.config({ paths: { vs: `${MONACO_BASE}/vs` } });
  require(['vs/editor/editor.main'],
    () => init().catch(e => { console.error(e); toast('Startup failed: ' + e.message, 'error'); }),
    () => { $('#editor').textContent = 'Could not load the Monaco editor - check your internet connection and reload.'; });
}

async function init() {
  S.meta = await api('GET', '/api/meta');
  if (!S.meta.languages.some(l => l.id === S.lang)) S.lang = S.meta.default_language;

  setupEditor();
  registerProviders();
  setupUi();

  $('#year-select').replaceChildren(...S.meta.years.map(y => el('option', { value: y }, y)));
  $('#lang-select').replaceChildren(...S.meta.languages.map(l => el('option', { value: l.id }, l.name)));
  $('#lang-select').value = S.lang;

  const route = parseHash() || store.get('last', null);
  S.year = route && S.meta.years.includes(route.year) ? route.year : S.meta.default_year;
  $('#year-select').value = S.year;
  showTab(S.tab);
  await loadCalendar();
  if (route && route.year === S.year && route.day) await openDay(route.year, route.day);
  else renderNoDay();

  if (!S.meta.session_set) toast('Tip: add your adventofcode.com session cookie in Settings to load inputs.');
  setInterval(tick, 1000);
}

function parseHash() {
  const m = location.hash.match(/^#\/(\d{4})\/(\d{1,2})$/);
  return m ? { year: Number(m[1]), day: Number(m[2]) } : null;
}

// ------------------------------------------------------------------ editor

function setupEditor() {
  monaco.editor.defineTheme('aoc', {
    base: 'vs-dark', inherit: true, rules: [],
    colors: {
      'editor.background': '#0f0f23',
      'editorGutter.background': '#0f0f23',
      'editor.lineHighlightBackground': '#1a1a38',
      'editorLineNumber.foreground': '#45456a',
      'editorLineNumber.activeForeground': '#cccccc',
      'editorWidget.background': '#1a1a38',
      'editorSuggestWidget.background': '#1a1a38',
      'editorHoverWidget.background': '#1a1a38',
    },
  });
  S.placeholder = monaco.editor.createModel('# Pick a day on the left to start.\n', 'python');
  S.editor = monaco.editor.create($('#editor'), {
    model: S.placeholder,
    theme: 'aoc',
    automaticLayout: true,
    fontFamily: "'Cascadia Code', 'JetBrains Mono', Consolas, monospace",
    fontSize: store.get('fontSize', 14),
    fontLigatures: true,
    minimap: { enabled: false },
    scrollBeyondLastLine: false,
    tabSize: 4,
    insertSpaces: true,
    readOnly: true,
    wordBasedSuggestions: 'off',
    quickSuggestions: { other: true, comments: false, strings: false },
    suggestOnTriggerCharacters: true,
    fixedOverflowWidgets: true,
    bracketPairColorization: { enabled: true },
    guides: { indentation: true, bracketPairs: true },
    padding: { top: 8 },
  });
  S.editor.onDidChangeModelContent(onEdit);
}

function onEdit() {
  if (!S.model || S.editor.getModel() !== S.model) return;
  S.dirty = true;
  setSaveState('unsaved');
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(() => saveNow(), 1000);
  clearTimeout(S.lintTimer);
  S.lintTimer = setTimeout(lint, 350);
  monaco.editor.setModelMarkers(S.model, 'run', []);
}

function setSaveState(state) {
  const text = { saved: '✓ saved', unsaved: '● unsaved', saving: 'saving…', error: '✗ not saved' }[state] || '';
  $('#save-state').textContent = text;
}

async function saveNow(explicit = false) {
  clearTimeout(S.saveTimer);
  const model = S.model;
  if (!model || !S.day) return;
  if (!S.dirty) { if (explicit) toast('Saved', 'good'); return; }
  const code = model.getValue();
  const { year, day } = S;
  setSaveState('saving');
  try {
    await api('PUT', `/api/solution/${year}/${day}`, { lang: S.lang, code });
    if (S.model === model && model.getValue() === code) { S.dirty = false; setSaveState('saved'); }
    if (explicit) toast('Saved', 'good');
  } catch (e) {
    setSaveState('error');
    toast('Saving failed: ' + e.message, 'error');
  }
}

const SEVERITY = () => ({
  error: monaco.MarkerSeverity.Error,
  warning: monaco.MarkerSeverity.Warning,
  info: monaco.MarkerSeverity.Info,
  hint: monaco.MarkerSeverity.Hint,
});

async function lint() {
  const model = S.model;
  if (!model) return;
  const version = model.getVersionId();
  try {
    const res = await api('POST', `/api/lang/${S.lang}/diagnostics`, { code: model.getValue(), path: S.path });
    if (model.isDisposed() || model.getVersionId() !== version) return;
    const sev = SEVERITY();
    monaco.editor.setModelMarkers(model, 'lint', res.items.map(d => ({
      startLineNumber: d.line, startColumn: d.column, endLineNumber: d.end_line, endColumn: d.end_column,
      severity: sev[d.severity] ?? sev.warning, message: d.message, source: d.source,
    })));
    const errors = res.items.filter(d => d.severity === 'error').length;
    const warnings = res.items.filter(d => d.severity === 'warning').length;
    $('#problems').replaceChildren(
      errors ? el('span', { class: 'err', title: 'Errors' }, `✖ ${errors}`) : '',
      warnings ? el('span', { class: 'warn', title: 'Warnings' }, `⚠ ${warnings}`) : '',
    );
  } catch { /* the next keystroke will try again */ }
}

function cursorPayload(model, pos) {
  return { code: model.getValue(), path: S.path, line: pos.lineNumber, column: pos.column - 1 };
}

function registerProviders() {
  const K = monaco.languages.CompletionItemKind;
  const kinds = {
    module: K.Module, class: K.Class, instance: K.Variable, function: K.Function, param: K.Variable,
    path: K.File, keyword: K.Keyword, property: K.Property, statement: K.Variable,
  };
  const registered = new Set();
  for (const lang of S.meta.languages) {
    if (registered.has(lang.monaco)) continue;
    registered.add(lang.monaco);
    const active = model => S.model === model && langInfo().monaco === lang.monaco;
    const base = () => `/api/lang/${S.lang}`;

    monaco.languages.registerCompletionItemProvider(lang.monaco, {
      triggerCharacters: ['.'],
      async provideCompletionItems(model, pos) {
        if (!active(model)) return { suggestions: [] };
        const word = model.getWordUntilPosition(pos);
        const range = new monaco.Range(pos.lineNumber, word.startColumn, pos.lineNumber, word.endColumn);
        try {
          const res = await api('POST', `${base()}/complete`, cursorPayload(model, pos));
          return {
            suggestions: res.items.map((it, i) => ({
              label: it.name, kind: kinds[it.type] ?? K.Text, detail: it.description,
              insertText: it.name, range, sortText: String(i).padStart(4, '0'),
            })),
          };
        } catch { return { suggestions: [] }; }
      },
    });

    monaco.languages.registerHoverProvider(lang.monaco, {
      async provideHover(model, pos) {
        if (!active(model) || !model.getWordAtPosition(pos)) return null;
        try {
          const res = await api('POST', `${base()}/hover`, cursorPayload(model, pos));
          if (!res.markdown) return null;
          const w = model.getWordAtPosition(pos);
          return {
            contents: [{ value: res.markdown }],
            range: new monaco.Range(pos.lineNumber, w.startColumn, pos.lineNumber, w.endColumn),
          };
        } catch { return null; }
      },
    });

    monaco.languages.registerSignatureHelpProvider(lang.monaco, {
      signatureHelpTriggerCharacters: ['(', ','],
      signatureHelpRetriggerCharacters: [')'],
      async provideSignatureHelp(model, pos) {
        if (!active(model)) return null;
        try {
          const res = await api('POST', `${base()}/signature`, cursorPayload(model, pos));
          const s = res.signature;
          if (!s) return null;
          return {
            value: {
              signatures: [{
                label: s.label,
                documentation: s.doc ? { value: s.doc } : undefined,
                parameters: s.params.map(p => ({ label: p.label })),
              }],
              activeSignature: 0,
              activeParameter: s.active ?? 0,
            },
            dispose() {},
          };
        } catch { return null; }
      },
    });

    monaco.languages.registerDocumentFormattingEditProvider(lang.monaco, {
      async provideDocumentFormattingEdits(model) {
        if (!active(model)) return [];
        try {
          const res = await api('POST', `${base()}/format`, { code: model.getValue(), path: S.path });
          if (res.code === model.getValue()) return [];
          return [{ range: model.getFullModelRange(), text: res.code }];
        } catch (e) {
          toast('Format failed: ' + e.message, 'error');
          return [];
        }
      },
    });
  }
}

function setModel(sol) {
  if (S.model) S.model.dispose();
  S.model = monaco.editor.createModel(sol.code, langInfo().monaco, monaco.Uri.file(sol.abs_path));
  S.path = sol.abs_path;
  S.editor.setModel(S.model);
  S.editor.updateOptions({ readOnly: false });
  S.dirty = false;
  setSaveState('saved');
  $('#file-title').textContent = sol.path;
  $('#file-title').title = sol.abs_path;
  lint();
  S.editor.focus();
}

// ------------------------------------------------------------------ calendar & days

async function loadCalendar(force = false) {
  const year = S.year;
  try {
    const cal = await api('GET', `/api/calendar/${year}?lang=${S.lang}${force ? '&force=true' : ''}`);
    if (year !== S.year) return;
    S.calendar = cal;
    renderDays();
    $('#user-line').textContent = cal.user ? `● ${cal.user}` : (S.meta.session_set ? 'session not verified' : 'not connected');
    $('#user-line').title = cal.user ? 'Logged in on adventofcode.com' : 'Add your session cookie in Settings';
    if (cal.warning) toast(cal.warning, 'error');
  } catch (e) {
    toast('Calendar: ' + e.message, 'error');
  }
}

function renderDays() {
  if (!S.calendar) return;
  const cal = S.calendar;
  $('#star-total').textContent = `${cal.days.reduce((a, d) => a + d.stars, 0)}★`;
  let countdownShown = false;
  $('#day-list').replaceChildren(...cal.days.map(d => {
    const active = cal.year === S.year && d.day === S.day;
    const btn = el('button', { onclick: () => openDay(cal.year, d.day) },
      el('span', { class: 'num' }, `Day ${String(d.day).padStart(2, ' ')}`),
      d.has_solution ? el('span', { class: 'dot', title: 'Solution file exists' }) : null,
      d.unlocked
        ? el('span', { class: 'stars', title: `${d.stars} of 2 stars` },
            el('span', { class: d.stars >= 1 ? 'star on' : 'star' }, '★'),
            el('span', { class: d.stars >= 2 ? 'star on' : 'star' }, '★'))
        : el('span', { title: 'Locked' }, '🔒'));
    if (!d.unlocked && !countdownShown) {
      countdownShown = true;
      btn.append(el('span', { class: 'countdown', dataset: { unlock: d.unlock_at } }));
    }
    return el('li', { class: [d.unlocked ? '' : 'locked', active ? 'active' : ''].join(' ') }, btn);
  }));
  tick();
}

function tick() {
  for (const c of document.querySelectorAll('.countdown')) {
    const left = (Date.parse(c.dataset.unlock) - Date.now()) / 1000;
    if (left <= 0) { loadCalendar(); return; }
    c.textContent = fmtCountdown(left);
  }
  if (S.run) $('#run-state').textContent = `running… ${((performance.now() - S.run.started) / 1000).toFixed(1)} s`;
}

async function openDay(year, day) {
  const seq = ++S.seq;
  await saveNow();
  await flushTests();
  if (seq !== S.seq) return;
  S.year = year;
  S.day = day;
  S.puzzle = null;
  S.input = null;
  S.tests = [];
  history.replaceState(null, '', `#/${year}/${day}`);
  store.set('last', { year, day });
  if (Number($('#year-select').value) !== year) $('#year-select').value = year;
  if (!S.calendar || S.calendar.year !== year) loadCalendar(); else renderDays();
  $('#file-title').textContent = `${year} · Day ${day}`;
  renderPuzzleLoading();
  $('#tab-input').replaceChildren();
  $('#tab-tests').replaceChildren();

  try {
    const sol = await api('GET', `/api/solution/${year}/${day}?lang=${S.lang}`);
    if (seq !== S.seq) return;
    setModel(sol);
    if (sol.created) {
      toast(`Created ${sol.path}`, 'good');
      loadCalendar();
    }
  } catch (e) {
    toast('Could not open the solution: ' + e.message, 'error');
  }
  loadPuzzle();
  loadTests();
  if (S.tab === 'input') loadInput();
}

// ------------------------------------------------------------------ right panel

function showTab(name) {
  S.tab = name;
  store.set('tab', name);
  for (const b of document.querySelectorAll('.tabs button')) b.classList.toggle('active', b.dataset.tab === name);
  for (const t of document.querySelectorAll('.tab')) t.classList.toggle('active', t.id === `tab-${name}`);
  if (name === 'input' && S.day) loadInput();
}

function settingsCallout(text) {
  return el('div', { class: 'callout' }, el('span', { class: 'spacer' }, text),
    el('button', { class: 'small', onclick: openSettings }, 'Settings'));
}

function renderNoDay() {
  $('#tab-puzzle').replaceChildren(el('div', { class: 'empty' },
    el('p', {}, 'Pick a day on the left. Its puzzle shows up here and a solution file is created for you.'),
    S.meta.session_set ? null : el('p', {}, 'To download your personal puzzle input, add your session cookie in Settings first.')));
}

function renderPuzzleLoading() {
  $('#tab-puzzle').replaceChildren(el('div', { class: 'empty' }, 'Loading puzzle…'));
}

async function loadPuzzle(refresh = false) {
  const { year, day } = S;
  if (!day) return;
  if (refresh) renderPuzzleLoading();
  try {
    const p = await api('GET', `/api/puzzle/${year}/${day}${refresh ? '?refresh=true' : ''}`);
    if (!sameDay(year, day)) return;
    S.puzzle = p;
    renderPuzzle();
  } catch (e) {
    if (!sameDay(year, day)) return;
    $('#tab-puzzle').replaceChildren(el('div', { class: 'empty' },
      el('p', {}, e.message),
      el('button', { onclick: () => loadPuzzle(true) }, 'Try again')));
  }
}

function renderPuzzle() {
  const p = S.puzzle;
  const known = p.known || {};
  const head = el('div', { class: 'panel-head' },
    el('a', { class: 'title', href: p.url, target: '_blank', rel: 'noopener', title: 'Open on adventofcode.com' }, `${p.year} · ${p.title}`),
    el('span', { class: 'spacer' }),
    el('button', { class: 'ghost small', title: 'Fetch the puzzle page again', onclick: () => loadPuzzle(true) }, '↻ Refresh'));

  const notes = [];
  if (!S.meta.session_set) notes.push(settingsCallout('Without a session cookie only part 1 is shown and your input can’t be loaded.'));
  else if (p.parts.length < 2 && known['1']?.correct) {
    notes.push(el('div', { class: 'callout' }, el('span', { class: 'spacer' }, 'Part 1 is solved. Part 2 is waiting.'),
      el('button', { class: 'small', onclick: () => loadPuzzle(true) }, 'Load part 2')));
  }

  const body = el('div', { class: 'puzzle' });
  body.innerHTML = p.parts.join('\n'); // sanitised on the server: no scripts, styles or handlers

  const answerRows = [1, 2].map(part => {
    const k = known[String(part)];
    if (!k) return null;
    const tried = (k.wrong || []).map(w => `${w.answer}${w.hint ? ` (${w.hint})` : ''}`).join(', ');
    if (!k.correct && !tried) return null;
    return el('div', {},
      `Part ${part}: `,
      k.correct ? el('code', {}, k.correct) : el('span', { class: 'muted' }, 'not solved'),
      tried ? el('span', { class: 'tried' }, `  · wrong: ${tried}`) : null);
  }).filter(Boolean);

  $('#tab-puzzle').replaceChildren(head, ...notes, body,
    answerRows.length ? el('div', { class: 'answers' }, ...answerRows) : '',
    submitForm(known));
}

function submitForm(known) {
  if (known['1']?.correct && known['2']?.correct) return el('div', { class: 'solved' }, '★★ Both parts solved');
  const part = el('select', {}, el('option', { value: 1 }, 'Part 1'), el('option', { value: 2 }, 'Part 2'));
  part.value = known['1']?.correct ? '2' : '1';
  const answer = el('input', { type: 'text', placeholder: 'Answer', spellcheck: 'false' });
  return el('form', {
    class: 'submit-form',
    onsubmit: e => { e.preventDefault(); submitAnswer(Number(part.value), answer.value, S.year, S.day); },
  }, el('span', { class: 'muted small' }, 'Submit'), part, answer, el('button', { type: 'submit', class: 'primary' }, 'Send'));
}

async function submitAnswer(part, answer, year, day) {
  answer = String(answer ?? '').trim();
  if (!answer) return toast('Enter an answer first');
  if (!confirm(`Send "${answer}" to adventofcode.com as the answer for ${year} day ${day}, part ${part}?`)) return;
  try {
    const r = await api('POST', `/api/submit/${year}/${day}`, { part, answer });
    const kind = r.correct ? 'good' : (r.status === 'wait' || r.status === 'duplicate' || r.status === 'already_solved') ? 'info' : 'error';
    toast(r.message, kind);
    logSubmission(part, answer, r);
    if (sameDay(year, day)) loadPuzzle(r.status === 'correct');
    if (r.status === 'correct') loadCalendar();
  } catch (e) {
    toast('Submit failed: ' + e.message, 'error');
  }
}

async function loadInput() {
  const { year, day } = S;
  if (!day) return;
  if (S.input && sameDay(S.input.year, S.input.day)) return;
  const box = $('#tab-input');
  box.replaceChildren(el('div', { class: 'empty' }, 'Loading input…'));
  try {
    const r = await api('GET', `/api/input/${year}/${day}`);
    if (!sameDay(year, day)) return;
    S.input = { ...r, year, day };
    box.replaceChildren(
      el('div', { class: 'panel-head' },
        el('span', { class: 'title' }, 'Puzzle input'),
        el('span', { class: 'muted small' }, `${r.lines} lines · ${r.chars} chars`),
        el('span', { class: 'spacer' }),
        el('button', { class: 'small', onclick: () => copyText(r.text) }, 'Copy')),
      el('pre', { class: 'input-text' }, r.text));
  } catch (e) {
    if (!sameDay(year, day)) return;
    box.replaceChildren(el('div', { class: 'empty' },
      el('p', {}, e.message),
      S.meta.session_set ? el('button', { onclick: () => loadInput() }, 'Try again')
        : el('button', { class: 'primary', onclick: openSettings }, 'Open settings')));
  }
}

// ------------------------------------------------------------------ tests

async function loadTests() {
  const { year, day } = S;
  try {
    const tests = await api('GET', `/api/tests/${year}/${day}`);
    if (!sameDay(year, day)) return;
    S.tests = tests;
    renderTests();
  } catch (e) {
    $('#tab-tests').replaceChildren(el('div', { class: 'empty' }, e.message));
  }
}

function scheduleTestsSave(delay = 600) {
  const { year, day } = S;
  const tests = S.tests;
  S.testsPending = { year, day, tests };
  clearTimeout(S.testsTimer);
  S.testsTimer = setTimeout(flushTests, delay);
}

async function flushTests() {
  clearTimeout(S.testsTimer);
  const pending = S.testsPending;
  if (!pending) return;
  S.testsPending = false;
  try { await api('PUT', `/api/tests/${pending.year}/${pending.day}`, pending.tests); }
  catch (e) { toast('Saving tests failed: ' + e.message, 'error'); }
}

function renderTests() {
  const head = el('div', { class: 'panel-head' },
    el('span', { class: 'title' }, 'Example tests'),
    el('span', { class: 'spacer' }),
    el('button', { class: 'small', title: 'Create tests from the examples in the puzzle text', onclick: importExamples }, '⇣ From puzzle'),
    el('button', { class: 'small', onclick: addTest }, '+ Add'),
    el('button', { class: 'small primary', onclick: () => runSolution('tests', [1, 2]) }, '▶ Run'));
  const body = S.tests.length
    ? S.tests.map(testCard)
    : [el('div', { class: 'empty' },
        el('p', {}, 'No tests yet. Paste an example from the puzzle together with its expected answer, or let “From puzzle” guess them.'),
        el('p', {}, 'Tests run both parts and compare the results (F7).'))];
  $('#tab-tests').replaceChildren(head, ...body);
}

function testCard(t, i) {
  const bind = field => e => { t[field] = e.target.value; scheduleTestsSave(); };
  const rows = Math.min(14, Math.max(3, (t.input || '').split('\n').length));
  return el('div', { class: 'test-card' },
    el('div', { class: 'test-head' },
      el('input', { type: 'text', value: t.name || '', placeholder: `Test ${i + 1}`, oninput: bind('name') }),
      el('button', {
        class: 'ghost small', title: 'Delete this test',
        onclick: () => { S.tests.splice(i, 1); scheduleTestsSave(0); renderTests(); },
      }, '✕')),
    el('textarea', { rows, spellcheck: 'false', placeholder: 'Example input', value: t.input || '', oninput: bind('input') }),
    el('div', { class: 'test-expected' },
      el('label', {}, 'Part 1', el('input', { type: 'text', placeholder: 'expected', value: t.expected1 || '', oninput: bind('expected1') })),
      el('label', {}, 'Part 2', el('input', { type: 'text', placeholder: 'expected', value: t.expected2 || '', oninput: bind('expected2') }))));
}

function addTest() {
  S.tests.push({ name: '', input: '', expected1: '', expected2: '' });
  scheduleTestsSave(0);
  renderTests();
  showTab('tests');
  const areas = document.querySelectorAll('#tab-tests textarea');
  areas[areas.length - 1]?.focus();
}

async function importExamples() {
  if (!S.puzzle) await loadPuzzle();
  const examples = S.puzzle?.examples || [];
  let added = 0, filled = 0;
  for (const ex of examples) {
    let t = ex.input ? S.tests.find(x => (x.input || '').trim() === ex.input.trim()) : S.tests[0];
    if (!t && ex.input) {
      t = { name: `Example ${S.tests.length + 1}`, input: ex.input, expected1: '', expected2: '' };
      S.tests.push(t);
      added++;
    }
    const key = `expected${ex.part}`;
    if (t && ex.expected && !t[key]) { t[key] = ex.expected; filled++; }
  }
  if (!added && !filled) toast('Nothing new found in the puzzle text');
  else toast(`Imported ${added} example(s) and ${filled} expected value(s). Please double-check them.`, 'good');
  scheduleTestsSave(0);
  renderTests();
}

// ------------------------------------------------------------------ running

function setRunning(on) {
  for (const id of ['run1', 'run2', 'run-tests']) $('#' + id).disabled = on;
  $('#stop').disabled = !on;
  if (!on) $('#run-state').textContent = '';
}

function logEl() { return $('#log'); }

function logAppend(node) {
  const log = logEl();
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  log.querySelector('.log-empty')?.remove();
  log.append(node);
  if (atBottom) log.scrollTop = log.scrollHeight;
}

function logStdout(text) {
  const log = logEl();
  let last = log.lastElementChild;
  if (!last || !last.classList.contains('stdout')) {
    last = el('pre', { class: 'stdout' });
    logAppend(last);
  }
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  last.append(text);
  if (atBottom) log.scrollTop = log.scrollHeight;
}

function logNote(text, cls = 'note') { logAppend(el('div', { class: cls }, text)); }

function errorCard(title, ev) {
  const card = el('div', { class: 'card error' },
    el('span', { class: 'label' }, title),
    el('span', {}, ev.message || 'Error'),
    ev.ms !== undefined ? el('span', { class: 'time' }, fmtMs(ev.ms)) : null);
  if (ev.traceback) card.append(el('details', {}, el('summary', {}, 'Traceback'), el('pre', {}, ev.traceback)));
  return card;
}

function markRunError(line, message) {
  if (!S.model || !line) return;
  const max = S.model.getLineCount();
  const ln = Math.min(Math.max(line, 1), max);
  monaco.editor.setModelMarkers(S.model, 'run', [{
    startLineNumber: ln, startColumn: 1, endLineNumber: ln, endColumn: S.model.getLineMaxColumn(ln),
    severity: monaco.MarkerSeverity.Error, message: `Runtime error: ${message}`, source: 'run',
  }]);
  S.editor.revealLineInCenterIfOutsideViewport(ln);
}

function resultCard(ev, run) {
  const title = ev.kind === 'test' ? `${ev.label} · part ${ev.part}` : `Part ${ev.part}`;
  if (ev.status === 'error') {
    if (run.sameFile) markRunError(ev.line, ev.message);
    if (ev.kind === 'test') run.failed++;
    return errorCard(title, ev);
  }
  if (ev.status === 'missing' || ev.status === 'none') {
    if (ev.kind === 'test' && ev.expected) run.failed++;
    const text = ev.status === 'missing' ? ev.message : `part${ev.part}() returned None`;
    return el('div', { class: 'card neutral' }, el('span', { class: 'label' }, title), el('span', { class: 'muted' }, text),
      ev.ms !== undefined ? el('span', { class: 'time' }, fmtMs(ev.ms)) : null);
  }
  // status ok
  const value = el('span', { class: 'value' }, ev.value);
  const time = el('span', { class: 'time' }, fmtMs(ev.ms));
  if (ev.kind === 'test') {
    if (!ev.expected) return el('div', { class: 'card neutral' }, el('span', { class: 'label' }, title), value, time);
    if (ev.passed) run.passed++; else run.failed++;
    return el('div', { class: `card ${ev.passed ? 'pass' : 'fail'}` },
      el('span', { class: 'label' }, `${ev.passed ? '✔' : '✘'} ${title}`), value,
      ev.passed ? null : el('span', { class: 'muted' }, `expected ${ev.expected}`), time);
  }
  const puzzle = S.puzzle && S.puzzle.year === run.year && S.puzzle.day === run.day ? S.puzzle : null;
  const known = puzzle?.known?.[String(ev.part)]?.correct;
  const wrong = (puzzle?.known?.[String(ev.part)]?.wrong || []).find(w => w.answer === ev.value.trim());
  let badge = null;
  if (known) badge = known === ev.value.trim()
    ? el('span', { class: 'badge good' }, '★ accepted answer')
    : el('span', { class: 'badge bad' }, `differs from accepted ${known}`);
  else if (wrong) badge = el('span', { class: 'badge bad' }, `already rejected${wrong.hint ? ` (${wrong.hint})` : ''}`);
  return el('div', { class: 'card ok' },
    el('span', { class: 'label' }, title), value, time, badge,
    el('span', { class: 'actions' },
      el('button', { class: 'small', onclick: () => copyText(ev.value) }, 'Copy'),
      known ? null : el('button', { class: 'small primary', onclick: () => submitAnswer(ev.part, ev.value, run.year, run.day) }, 'Submit')));
}

function logSubmission(part, answer, r) {
  const cls = r.correct ? 'pass' : (r.status === 'wrong' || r.status === 'wrong_level') ? 'fail' : 'neutral';
  logAppend(el('div', { class: `card ${cls}` },
    el('span', { class: 'label' }, `Submitted part ${part}`),
    el('span', { class: 'value' }, answer),
    el('span', {}, r.message)));
}

const STACK_OVERFLOW = [3221225725, -1073741571];

function handleEvent(ev, run) {
  switch (ev.type) {
    case 'started': run.id = ev.run_id; break;
    case 'stdout': logStdout(ev.text); break;
    case 'truncated': logNote(ev.message); break;
    case 'job_start': break;
    case 'load_error':
      if (run.sameFile) markRunError(ev.line, ev.message);
      logAppend(errorCard('Could not load the solution', ev));
      run.crashed = true;
      break;
    case 'result': logAppend(resultCard(ev, run)); break;
    case 'fatal': logAppend(errorCard('Run failed', ev)); break;
    case 'exit': {
      if (ev.stopped) logNote('■ Stopped.');
      else if (ev.timed_out) logNote(`⏱ Stopped after ${ev.timeout} s (timeout - change it in Settings).`);
      else if (STACK_OVERFLOW.includes(ev.code)) logNote('The process crashed with a stack overflow - the recursion is too deep.', 'summary bad');
      else if (ev.code !== 0 && !run.crashed) logNote(`Process exited with code ${ev.code}.`, 'summary bad');
      if (run.mode === 'tests' && (run.passed || run.failed)) {
        const ok = run.failed === 0;
        logNote(`${ok ? '✔' : '✘'} ${run.passed}/${run.passed + run.failed} tests passed`, `summary ${ok ? 'good' : 'bad'}`);
      }
      break;
    }
    default: break;
  }
}

async function runSolution(mode, parts) {
  if (!S.day || !S.model) return toast('Open a day first');
  if (S.run) return toast('Already running - stop it first');
  const run = { id: null, mode, started: performance.now(), year: S.year, day: S.day, passed: 0, failed: 0, crashed: false, sameFile: true };
  S.run = run;
  setRunning(true);
  try {
    await saveNow();
    if (mode === 'tests') await flushTests();
    monaco.editor.setModelMarkers(S.model, 'run', []);
    const label = mode === 'tests' ? 'tests' : `part ${parts.join(' + ')}`;
    logAppend(el('div', { class: 'log-head' }, `▶ ${run.year} day ${run.day} · ${label} · ${new Date().toLocaleTimeString()}`));
    const model = S.model;

    const res = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ year: run.year, day: run.day, lang: S.lang, mode, parts }),
    });
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = errorText(await res.json()) || msg; } catch { /* keep status text */ }
      logAppend(errorCard('Run failed', { message: msg }));
      if (/session cookie/i.test(msg)) toast(msg, 'error');
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, nl);
        buffer = buffer.slice(nl + 1);
        run.sameFile = S.model === model;
        if (line.trim()) handleEvent(JSON.parse(line), run);
      }
    }
  } catch (e) {
    logAppend(errorCard('Run failed', { message: e.message }));
  } finally {
    S.run = null;
    setRunning(false);
  }
}

async function stopRun() {
  if (!S.run?.id) return;
  try { await api('POST', `/api/run/${S.run.id}/stop`); } catch (e) { toast(e.message, 'error'); }
}

// ------------------------------------------------------------------ settings

async function openSettings() {
  const dlg = $('#settings');
  const form = $('#settings-form');
  try {
    const cfg = await api('GET', '/api/config');
    form.session.value = '';
    form.session.placeholder = cfg.session_set ? `saved (…${cfg.session_hint}) - paste a new one to replace it` : 'paste the cookie value here';
    form.clear_session.checked = false;
    form.contact.value = cfg.contact;
    form.python_path.value = cfg.python_path;
    form.timeout.value = cfg.timeout;
    $('#config-path').textContent = cfg.config_path;
    $('#conn-result').textContent = '';
    $('#conn-result').className = 'small';
    dlg.showModal();
  } catch (e) {
    toast('Could not load settings: ' + e.message, 'error');
  }
}

async function saveSettings() {
  const form = $('#settings-form');
  const body = {
    contact: form.contact.value,
    python_path: form.python_path.value,
    timeout: Number(form.timeout.value) || 60,
    clear_session: form.clear_session.checked,
  };
  if (form.session.value.trim()) body.session = form.session.value.trim();
  await api('PUT', '/api/config', body);
  form.session.value = '';
  const before = S.meta.session_set;
  S.meta = await api('GET', '/api/meta');
  if (before !== S.meta.session_set) {
    await loadCalendar(true);
    if (S.day) { S.input = null; loadPuzzle(); if (S.tab === 'input') loadInput(); }
  }
}

// ------------------------------------------------------------------ layout & wiring

function splitter(handle, cls, onDrag) {
  handle.addEventListener('pointerdown', e => {
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    handle.classList.add('active');
    document.body.classList.add('dragging', cls);
    const move = ev => onDrag(ev);
    const up = () => {
      handle.classList.remove('active');
      document.body.classList.remove('dragging', cls);
      handle.removeEventListener('pointermove', move);
      handle.removeEventListener('pointerup', up);
      handle.removeEventListener('pointercancel', up);
    };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', up);
    handle.addEventListener('pointercancel', up);
  });
}

function setupUi() {
  const root = document.documentElement.style;
  const rightW = store.get('rightW', null), outH = store.get('outputH', null);
  if (rightW) root.setProperty('--right-w', rightW + 'px');
  if (outH) root.setProperty('--output-h', outH + 'px');
  splitter($('#split-right'), 'v', e => {
    const w = Math.round(Math.min(Math.max(window.innerWidth - e.clientX, 280), window.innerWidth - 520));
    root.setProperty('--right-w', w + 'px');
    store.set('rightW', w);
  });
  splitter($('#split-output'), 'h', e => {
    const rect = $('#center').getBoundingClientRect();
    const h = Math.round(Math.min(Math.max(rect.bottom - e.clientY, 60), rect.height - 160));
    root.setProperty('--output-h', h + 'px');
    store.set('outputH', h);
  });

  $('#year-select').addEventListener('change', async e => {
    await saveNow();
    S.year = Number(e.target.value);
    await loadCalendar();
  });
  $('#lang-select').addEventListener('change', async e => {
    await saveNow();
    S.lang = e.target.value;
    store.set('lang', S.lang);
    await loadCalendar();
    if (S.day) openDay(S.year, S.day);
  });
  for (const b of document.querySelectorAll('.tabs button')) b.addEventListener('click', () => showTab(b.dataset.tab));

  $('#run1').addEventListener('click', () => runSolution('input', [1]));
  $('#run2').addEventListener('click', () => runSolution('input', [2]));
  $('#run-tests').addEventListener('click', () => runSolution('tests', [1, 2]));
  $('#stop').addEventListener('click', stopRun);
  $('#clear-log').addEventListener('click', () => logEl().replaceChildren());
  $('#format-btn').addEventListener('click', () => {
    if (!S.model) return;
    S.editor.focus();
    S.editor.getAction('editor.action.formatDocument').run();
  });

  $('#settings-btn').addEventListener('click', openSettings);
  $('#settings-cancel').addEventListener('click', () => $('#settings').close());
  $('#settings-form').addEventListener('submit', async e => {
    e.preventDefault();
    try { await saveSettings(); $('#settings').close(); toast('Settings saved', 'good'); }
    catch (err) { toast('Saving settings failed: ' + err.message, 'error'); }
  });
  $('#test-conn').addEventListener('click', async () => {
    const out = $('#conn-result');
    out.className = 'small';
    out.textContent = 'checking…';
    try {
      await saveSettings();
      const r = await api('POST', '/api/connection');
      out.textContent = r.message;
      out.className = `small ${r.ok ? 'good' : 'bad'}`;
    } catch (err) {
      out.textContent = err.message;
      out.className = 'small bad';
    }
  });

  // Capture phase so the shortcuts work inside Monaco too and never fire twice.
  window.addEventListener('keydown', e => {
    const actions = {
      F5: () => runSolution('input', [1]),
      F6: () => runSolution('input', [2]),
      F7: () => runSolution('tests', [1, 2]),
    };
    if (actions[e.key] && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) actions[e.key]();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      e.stopPropagation();
      saveNow(true);
    }
  }, true);

  window.addEventListener('hashchange', () => {
    const r = parseHash();
    if (r && S.meta.years.includes(r.year) && !sameDay(r.year, r.day)) openDay(r.year, r.day);
  });

  window.addEventListener('beforeunload', () => {
    if (S.dirty && S.model && S.day) {
      fetch(`/api/solution/${S.year}/${S.day}`, {
        method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lang: S.lang, code: S.model.getValue() }),
      });
    }
    if (S.testsPending) {
      const p = S.testsPending;
      fetch(`/api/tests/${p.year}/${p.day}`, {
        method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p.tests),
      });
    }
  });
}
