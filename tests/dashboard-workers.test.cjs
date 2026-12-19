const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const dashboard = fs.readFileSync(path.join(__dirname, '../dashboard.html'), 'utf8');
const renderSource = dashboard.slice(dashboard.indexOf('function showWorkers('), dashboard.indexOf('const setup ='));

function element(tag, textContent = '') {
  return {
    tag, textContent, dataset: {}, children: [],
    setAttribute() {},
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
  };
}

function fixture() {
  const workersList = element('ul');
  workersList.querySelectorAll = () => [];
  const summary = element('p');
  const context = vm.createContext({
    workersList, element, confirmDialog: {}, workerEdit: {}, previousWorkers: '', restartManager: {},
    connection: element('span'), role: 'admin', strictPairing: true,
    document: {querySelector: selector => selector === '#worker-summary' ? summary : element('div')},
  });
  vm.runInContext(renderSource, context);
  return {context, workersList, summary};
}

const status = {
  manager_name: 'Studio', manager_version: '4.5', renderer_name: 'Blender',
  workers: [
    {id: 'desk', name: 'Desk', online: true, version: '4.5'},
    {id: 'spare', name: 'Spare', online: false, wake_configured: true},
  ],
};

test('shows queue host, versioned online worker, and offline worker with wake action', async () => {
  const {context, workersList, summary} = fixture();
  const calls = [];
  context.request = async (...args) => { calls.push(args); };
  context.showWorkers(status);

  assert.equal(summary.textContent, '1 ready · 0 rendering · 1 offline');
  const [host, desk, spare] = workersList.children;
  assert.equal(host.children[0].textContent, 'Studio');
  assert.equal(desk.children[1].textContent, 'Ready to render');
  assert.match(desk.children.find(node => node.tag === 'details').children[1].textContent, /Blender 4\.5/);
  assert.match(spare.children[1].textContent, /^Offline/);
  const management = spare.children.find(node => node.tag === 'details');
  const wake = spare.children.find(node => node.tag === 'button');
  assert.equal(wake.textContent, 'Wake up');
  assert.ok(management.children.flatMap(node => node.children)
    .some(node => node.textContent === 'Change wake address'));
  assert.equal(wake.disabled, false);
  await wake.onclick();
  assert.equal(calls[0][0], '/worker-command');
  assert.equal(calls[0][2].id, 'spare');
  assert.equal(calls[0][2].action, 'wake');
  assert.equal(spare.children.find(node => node.className === 'worker-feedback').textContent, 'Wake packet sent.');
});

test('retries the same worker snapshot after rendering throws', () => {
  const {context, workersList} = fixture();
  const replaceChildren = workersList.replaceChildren;
  workersList.replaceChildren = () => { throw Error('Temporary render failure'); };
  assert.throws(() => context.showWorkers(status), /Temporary render failure/);

  workersList.replaceChildren = replaceChildren;
  context.showWorkers(status);
  assert.equal(workersList.children.length, 3);
  const rendered = workersList.children;
  context.showWorkers(status);
  assert.equal(workersList.children, rendered);
});

test('a read-only viewer sees the host and workers without management controls', () => {
  const {context, workersList} = fixture();
  context.role = 'viewer';
  context.showWorkers(status);
  assert.equal(workersList.children.length, 3);
  assert.ok(workersList.children.every(row => row.children.every(node => node.tag !== 'button' && node.children.every(child => child.tag !== 'div'))));
});

test('shows assigned job without replacing worker state', () => {
  const {context, workersList} = fixture();
  context.showWorkers({...status, workers: [{...status.workers[0], rendering:true, frame:7, job_name:'Shot A'}]});
  const desk = workersList.children[1];
  assert.equal(desk.children[1].textContent, 'Rendering frame 7');
  assert.equal(desk.children[2].textContent, 'Shot A');
});

test('task size drafts survive row refreshes and clear after saving only that job', async () => {
  const start = dashboard.indexOf('const batchDrafts');
  const ctx = vm.createContext({element});
  vm.runInContext(dashboard.slice(start, dashboard.indexOf("request('/render-settings').then(settings", start)), ctx);
  const make = id => ctx.batchControl('Size', 4, async () => {}, id);
  const form = make('a');
  form.children[1].value = '23';
  form.children[1].oninput();
  assert.equal(make('b').children[1].value, 4);
  const restored = make('a');
  assert.equal(restored.children[1].value, '23');
  await restored.onsubmit({preventDefault() {}});
  assert.equal(make('a').children[1].value, 4);

  const submissions = [];
  const smart = ctx.batchControl('Size', -1, (...args) => submissions.push(args), 'smart', true);
  const choice = smart.children[2].children[0];
  assert.equal(choice.checked, true);
  choice.checked = false;
  choice.onchange();
  await smart.onsubmit({preventDefault() {}});
  assert.equal(submissions[0][0], 'smart');
  assert.equal(submissions[0][1].super_smart, 0);
});

test('job cards group output controls and separate primary actions from secondary actions', async () => {
  const uiElement = (tag, text, className) => Object.assign(element(tag, text), {
    className, blur() {}, classList: {add() {}}, prepend(...children) { this.children.unshift(...children); },
    cloneNode() { return uiElement(tag, text, className); }
  });
  const context = vm.createContext({
    element: uiElement, jobSort: 'queue', collapsedJobs: new Set(), expandedJobs: new Set(), showPreviews: true, canOpenFolder: true,
    role: 'admin', canManageJobs() { return this.role !== 'viewer'; },
    activeStates: ['Queued', 'Rendering', 'Paused'], workerOptions: [], studioRendering: null,
    batchControl: () => uiElement('form'), addReorderControl() {}
  });
  vm.runInContext('function canManageJobs() { return role !== "viewer"; }', context);
  vm.runInContext(dashboard.slice(dashboard.indexOf('function actionButton('), dashboard.indexOf('function canManageJobs(')), context);
  vm.runInContext(dashboard.slice(dashboard.indexOf('const priorityLevels ='), dashboard.indexOf('function compareQueuePosition(')), context);
  const model = {id:'job', name:'01_Long_Underscore_Title', total:20, frames:['frame_0001.png'],
    output_folder:String.raw`F:\\Projects\\Long_Output_Folder`, has_log:true};
  const find = (root, predicate) => predicate(root) ? root
    : root.children.map(child => find(child, predicate)).find(Boolean);
  for (const [state, label] of [['Rendering',null], ['Queued',null], ['Paused',null],
    ['Failed','Retry remaining frames'], ['Complete','Accept render']]) {
    const card = context.jobCard({...model, state});
    const row = find(card, node => node.className === 'job-output-row');
    assert.ok(row.children.some(node => node.textContent === model.output_folder));
    assert.ok(row.children.some(node => node.textContent === 'Copy original path'));
    const controls = find(card, node => node.className === 'job-controls');
    assert.deepEqual(controls.children.map(node => node.textContent), label ? [label] : []);
    const shortcuts = find(card, node => node.className === 'job-shortcuts');
    const icons = shortcuts.children.map(node => node.dataset.cardIcon);
    if (['Rendering', 'Queued', 'Paused'].includes(state)) {
      assert.deepEqual(icons, ['frames', state === 'Paused' ? 'resume' : 'pause', 'priority', 'details']);
    } else assert.deepEqual(icons, ['frames', 'details']);
    assert.ok(find(card, node => node.className === 'job-actions'));
  }
  const queued = context.jobCard({...model, state:'Queued'});
  const priority = find(queued, node => node.className === 'job-priority');
  assert.equal(priority.tag, 'button');
  assert.equal(priority.textContent, 'Priority · Normal');
  assert.ok(find(queued, node => node.className === 'job-details').hidden);
  assert.ok(find(queued, node => node.dataset.cardIcon === 'pause'));
  const failed = context.jobCard({...model, state:'Failed', error:'Missing linked asset · concrete_basecolor.exr'});
  assert.equal(find(failed, node => node.className === 'job-note').textContent, 'Missing linked asset · concrete_basecolor.exr');
  assert.ok(find(find(failed, node => node.className === 'job-controls'), node => node.textContent === 'See what’s missing'));
  assert.ok(find(find(failed, node => node.className === 'job-actions'), node => node.textContent === 'Retry remaining frames'));
  assert.ok(find(failed, node => node.textContent === 'Mark finished'));
  assert.equal(find(failed, node => node.textContent === 'Abort'), undefined);
  assert.equal(failed.onclick, undefined);
  const done = {...model, state:'Finished', frames:Array(20).fill('frame.png'),
    render_started_at:1000, render_ended_at:4724};
  const collapsed = context.jobCard(done);
  assert.equal(find(collapsed, node => node.tag === 'progress'), undefined);
  let clicked = 0;
  find(collapsed, node => node.className === 'job-fold').click = () => clicked++;
  collapsed.onclick({target:{closest:() => true}});
  assert.equal(clicked, 0);
  collapsed.onclick({target:{closest:() => null}});
  assert.equal(clicked, 1);
  context.expandedJobs.add(done.id);
  const expanded = context.jobCard(done);
  const progress = find(expanded, node => node.tag === 'progress');
  assert.equal(progress.hidden, false);
  assert.equal(progress.value, 20);
  assert.equal(progress.max, 20);
  const timing = find(expanded, node => node.className === 'job-timing');
  assert.deepEqual(timing.children.filter(node => node.tag === 'dt').map(node => node.textContent),
    ['Render started', 'Render ended', 'Elapsed duration']);
  assert.equal(timing.children.at(-1).textContent, '1 h 2 min 4 s');
  const starting = context.jobCard({...model, state:'Rendering', frames:[]});
  const startingProgress = find(starting, node => node.tag === 'progress');
  assert.equal(startingProgress.hidden, false);
  assert.equal(startingProgress.value, 0);
  const historical = context.jobCard({...done, error:'Missing linked asset'});
  assert.ok(find(historical, node => node.textContent === 'Previous issue · Missing linked asset'));
  assert.ok(find(historical, node => node.textContent === 'Job details'));
  assert.equal(find(historical, node => node.textContent === 'See what’s missing'), undefined);
  vm.runInContext("jobShortcuts = ['folder', 'finish', 'delete']", context);
  const iconList = card => find(card, node => node.className === 'job-shortcuts')
    .children.map(node => node.dataset.cardIcon);
  const customized = context.jobCard({...model, state:'Queued'});
  assert.deepEqual(iconList(customized), ['folder', 'finish', 'delete', 'details']);
  const calls = [];
  context.request = async (...args) => { calls.push(args); };
  context.refreshJobs = async () => {};
  const folderShortcut = find(customized, node => node.dataset.cardIcon === 'folder');
  const folderInDetails = find(customized, node => node.textContent === 'Open output folder');
  await folderShortcut.onclick({currentTarget:folderShortcut});
  await folderInDetails.onclick({currentTarget:folderInDetails});
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[0], calls[1]);
  assert.equal(calls[0][0], '/open-output');
  assert.equal(calls[0][2].id, model.id);
  assert.deepEqual(iconList(context.jobCard({...model, state:'Rendering'})), ['folder', 'finish', 'details']);
  context.canOpenFolder = false;
  assert.deepEqual(iconList(context.jobCard({...model, state:'Queued'})), ['finish', 'delete', 'details']);
  context.role = 'viewer';
  const viewerCard = context.jobCard({...model, state:'Rendering'});
  assert.equal(find(viewerCard, node => node.className === 'job-controls').children.length, 0);
  assert.equal(find(viewerCard, node => node.className === 'job-actions').hidden, true);
  assert.equal(find(viewerCard, node => node.className === 'job-priority'), undefined);
  assert.equal(find(context.jobCard({...model, state:'Failed'}), node => node.textContent === 'Mark finished'), undefined);
  assert.ok(find(viewerCard, node => node.textContent === 'Copy original path'));
});

test('display sorting orders jobs without mutating queue order', () => {
  const context = vm.createContext({});
  vm.runInContext(dashboard.slice(dashboard.indexOf('const jobNameOrder'), dashboard.indexOf('function boardGroup')), context);
  const jobs = [
    {name:'Shot 2', sequence:2, state:'Finished'},
    {name:'Shot 10', sequence:1, state:'Queued'},
    {name:'Shot 1', sequence:3, state:'Finished', finished_at:120},
    {name:'Shot 3', sequence:4, state:'Finished', finished_at:100},
  ];
  for (const [sort, expected] of Object.entries({
    queue:[2,1,3,4], 'name-asc':[3,2,4,1], 'name-desc':[1,4,2,3],
    'submitted-asc':[1,2,3,4], 'submitted-desc':[4,3,2,1],
    'finished-asc':[4,3,2,1], 'finished-desc':[3,4,2,1],
    'done-first':[4,3,2,1], 'done-last':[1,4,3,2],
  })) {
    assert.deepEqual(Array.from(context.sortJobMatches(jobs, sort), job => job.sequence), expected, sort);
  }
  assert.deepEqual(jobs.map(job => job.sequence), [2,1,3,4]);
});

test('complexity chart preserves peaks, worker colors and selected frame across zoom and refresh', () => {
  const context = vm.createContext({
    element(tag, label) {
      const node = element(tag, label);
      node.style = {};
      if (tag === 'canvas') {
        node.clientWidth = 240;
        node.getContext = () => ({fillRect() {}});
        node.getBoundingClientRect = () => ({left: 0, width: 240});
      }
      return node;
    },
    getComputedStyle: () => ({getPropertyValue: name => name}),
  });
  const source = dashboard.slice(dashboard.indexOf('function complexityHeatmap('),
                                 dashboard.indexOf('function jobProgress('));
  const chart = vm.runInContext(source + '\ncomplexityHeatmap()', context);
  const frames = Array.from({length: 1449}, (_, index) => ({
    frame: index * 2 + 1, work: index === 400 ? 10 : 1,
    evidence: 'measured', worker: index < 30 ? 'A' : 'B', seconds: 2, forecast: 3,
  }));
  chart.update({revision: 'first', frames});
  const [, , , canvas, axis, legend, slider, detail, actions] = chart.panel.children;
  assert.match(axis.children[1].textContent, /Peak 10.00/);
  const color = legend.children[1].style.color;
  canvas.onclick({clientX: 66});
  assert.match(detail.textContent, /Frames .*measured peak 10.00/);
  slider.value = '400';
  slider.oninput();
  actions.children[0].onclick();
  assert.equal(legend.children.length, 1);
  assert.equal(legend.children[0].style.color, color);
  chart.update({revision: 'next', frames});
  assert.equal(slider.value, 400);
  assert.match(detail.textContent, /Frame 801 .*Forecast 3.00 s .*Actual 2.00 s/);
  actions.children[1].onclick();
  assert.equal(slider.max, 1448);
});
