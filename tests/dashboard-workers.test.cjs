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
