// Claude at work in a room (deploy/desktop/loyd-work on the computer, /api/work/* here). binsky
// 2027-01-01: Claude Code working inside a room. It sits at the top of the room's Code tab: say
// what to do, watch its steps, see what it changed, then Keep it or Throw it away. Claude works on
// a copy (a branch of its own), never your checkout, and can read and edit files only.
// Uses app.js's el, api, q, me, cur and code.js's changeBody. Text goes on the page as text.
'use strict';

const WORK_STATE = { working: 'Working', done: 'Done, waiting for you', failed: 'Stopped or failed', kept: 'Kept', dropped: 'Thrown away' };
const STEP = { Read: 'Reading', Glob: 'Looking for', Find: 'Looking for', Ls: 'Listing', Grep: 'Searching for', Edit: 'Editing', Write: 'Writing' };

async function drawClaude(s, box) {
  if (!me.work || !me.operator || me.hosted) return box.replaceChildren();
  box.classList.add('room-claude');
  let r;
  try { r = await api('work/jobs' + q({ place: s.place, id: s.project })); } catch (x) {
    return box.replaceChildren(el('h3', {}, 'Claude'), el('p', { class: 'err' }, x.message));
  }
  if (!box.isConnected) return;
  const head = el('h3', {}, 'Claude', el('span', { class: 'open-tag', title: 'Claude Code on this computer, on your claude.ai plan' }, 'On your plan'));
  if (!r.tie) return box.replaceChildren(head, await pickRepo(s, box));
  const t = r.tie;
  const where = el('p', { class: 'meta' }, `Works in ${t.name} on this computer, on a copy of its own. `,
    el('button', { type: 'button', class: 'linkish', onclick: async () => box.replaceChildren(head, await pickRepo(s, box, t.repo)) }, 'Change'));
  if (t.never) return box.replaceChildren(head, where, el('p', { class: 'stop' }, 'This is hihilabs\u2019 own code. It is changed only from an editor session, never from the app, so Claude won\u2019t take jobs here.'));
  const running = r.running && r.running[0];
  let engines = [];
  if (!running) { try { engines = (await api('work/repos')).engines || []; } catch { /* Claude only */ } }
  if (!box.isConnected) return;
  box.replaceChildren(head, where, running ? watchRun(s, box, running.run, running.ask) : askBox(s, box, engines),
    ...r.jobs.filter(j => j.state !== 'working' || !running).map(j => jobCard(s, box, j)));
}

async function pickRepo(s, box, now = '') {
  let r;
  try { r = await api('work/repos'); } catch (x) { return el('p', { class: 'err' }, x.message); }
  if (!r.claude && !(r.engines || []).some(e => !e.off)) return el('p', { class: 'meta' }, 'Neither Claude Code nor Pi is set up on this computer, so nobody can take jobs here.');
  if (!r.repos.length) return el('p', { class: 'meta' }, `No git repositories in your code folders (${r.roots.join(', ') || 'none yet'}). Put the project's code in one of them, or set HIHI_WORK_DIRS.`);
  const pick = el('select', { 'aria-label': 'Repository' }, ...r.repos.map(x => el('option', { value: x.path, selected: x.path === now }, x.name + (x.never ? ' (hihilabs, looks only)' : '') + '  ' + x.path)));
  const err = el('p', { class: 'err' });
  return el('div', { class: 'quick' }, el('p', { class: 'meta' }, `Which repository on this computer is ${s.title}'s code? Claude works on a copy of it.`), pick,
    el('button', { type: 'button', class: 'go', onclick: async () => {
      try { await api('work/tie', { place: s.place, id: s.project, repo: pick.value }); drawClaude(s, box); } catch (x) { err.textContent = x.message; }
    } }, 'Use it'), err);
}

// Who takes the job: Claude Code, or Pi when it is set up on a local model or a plan (loyd-work).
function askBox(s, box, engines = []) {
  const text = el('textarea', { rows: 3, placeholder: 'What should Claude do? For example: add a dark mode toggle to the settings page', 'aria-label': 'A job for Claude' });
  const err = el('p', { class: 'err' });
  const usable = engines.filter(e => !e.off);
  const pick = usable.length > 1 ? el('select', { 'aria-label': 'Who does it', onchange: () => { go.textContent = `Give it to ${pick.selectedOptions[0].dataset.name}`; } },
    ...usable.map(e => el('option', { value: e.id, 'data-name': e.name, title: e.plan }, `${e.name} (${e.plan})`))) : null;
  const off = engines.filter(e => e.off).map(e => el('p', { class: 'meta' }, `${e.name} is here but not set up: ${e.off}`));
  const go = el('button', { type: 'button', class: 'go', onclick: async () => {
    const ask = text.value.trim();
    if (!ask) return text.focus();
    go.disabled = true;
    try { await api('work/start', { place: s.place, id: s.project, ask, engine: pick ? pick.value : 'claude' }); drawClaude(s, box); }
    catch (x) { err.textContent = x.message; go.disabled = false; }
  } }, 'Give it to Claude');
  return el('div', { class: 'claude-ask' }, text, ...off, el('div', { class: 'quick' }, pick, go,
    el('span', { class: 'meta' }, 'It reads and edits files on a copy. It can\u2019t run commands. Nothing reaches your checkout until you press Keep.')), err);
}

// A job as it runs: each step as it comes, then what it said and what it changed.
function watchRun(s, box, run, ask) {
  const steps = el('ol', { class: 'claude-steps' });
  const said = el('div', {});
  const stop = el('button', { type: 'button', onclick: () => api('work/stop', { run }).catch(() => {}) }, 'Stop');
  const card = el('div', { class: 'card claude-run' }, el('p', {}, el('b', {}, 'On it: '), clip(ask, 240)), steps, said, el('div', { class: 'quick' }, stop));
  (async () => {
    let at = 0;
    await new Promise(go => setTimeout(go));             // the card goes on the page first
    while (card.isConnected) {
      let r;
      try { r = await api('work/run' + q({ run, at })); } catch (x) { said.replaceChildren(el('p', { class: 'err' }, x.message)); break; }
      for (const ev of r.events) {
        if (ev.kind === 'tool') {
          const a = ev.args || {};
          steps.append(el('li', {}, `${STEP[ev.name] || ev.name} `, el('code', {}, a.file_path || a.path || a.pattern || a.glob || '')));
        } else if (ev.kind === 'error') said.append(el('p', { class: 'err' }, ev.text));
        else if (ev.kind === 'done') {
          if (ev.end && ev.end.text) said.append(el('p', { class: ev.end.kind === 'answer' ? 'said' : 'err' }, ev.end.text));
        }
      }
      at = r.at;
      if (r.done) { stop.remove(); setTimeout(() => { if (box.isConnected) drawClaude(s, box); }, 400); break; }
    }
  })();
  return card;
}

function jobCard(s, box, j) {
  const open = j.state === 'done' || j.state === 'failed';
  const err = el('p', { class: 'err' }), shown = el('div', {});
  const act = (verb, call) => el('button', { type: 'button', class: verb === 'Keep' ? 'go' : null, onclick: async e => {
    const b = e.currentTarget;
    if (verb === 'Throw away' && b.dataset.sure !== '1') { b.dataset.sure = '1'; b.textContent = 'Tap again: the copy and its branch go'; return; }
    b.disabled = true; err.textContent = '';
    try { await call(); drawClaude(s, box); } catch (x) { err.textContent = x.message; b.disabled = false; }
  } }, verb);
  const see = el('button', { type: 'button', onclick: async () => {
    if (shown.childElementCount) return shown.replaceChildren();
    shown.replaceChildren(el('p', { class: 'meta' }, 'Loading\u2026'));
    try { shown.replaceChildren(el('div', { class: 'code-view' }, ...changeBody(await api('work/diff' + q({ job: j.id }))))); }
    catch (x) { shown.replaceChildren(el('p', { class: 'err' }, x.message)); }
  } }, j.files ? `See changes (${j.files} file${j.files > 1 ? 's' : ''})` : 'See changes');
  return el('details', { class: 'card claude-job', open },
    el('summary', {}, clip(j.ask, 110), ' ', el('span', { class: 'meta' }, `${WORK_STATE[j.state] || j.state}${j.started ? ' \u00b7 ' + ago(new Date(j.started * 1000).toISOString()) : ''}`)),
    j.said && el('p', { class: 'said' }, j.said),
    open && el('div', { class: 'quick' }, see, act('Keep', () => api('work/keep', { job: j.id })), act('Throw away', () => api('work/drop', { job: j.id }))),
    j.state === 'kept' && el('p', { class: 'meta' }, `Merged into ${j.kept_on || 'your branch'}.`),
    err, shown);
}
