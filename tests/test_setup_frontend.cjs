const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const staticDir = path.join(__dirname, '..', 'static');
const setupHtml = fs.readFileSync(path.join(staticDir, 'setup.html'), 'utf8');
const setupScript = fs.readFileSync(path.join(staticDir, 'setup.js'), 'utf8');

async function runSetup({ cloudOnly, recovery }) {
  const nodes = new Map([...setupHtml.matchAll(/\bid="([^"]+)"/g)].map(([, id]) => {
    const events = {};
    return [id, { value: '', checked: false, disabled: false, events, addEventListener: (name, listener) => { events[name] = listener; } }];
  }));
  const key = 'fixture-admin-key';
  const storage = new Map();
  const redirects = [];
  const requests = [];
  let submitted = false;
  nodes.get('api-only').checked = cloudOnly;
  nodes.get('admin-key').value = key;

  const context = {
    document: { getElementById: id => nodes.get(id), querySelectorAll: () => [], addEventListener() {} },
    window: { addEventListener() {}, location: { replace: url => redirects.push(url) } },
    localStorage: {
      getItem: name => storage.get(name) ?? null,
      setItem: (name, value) => storage.set(name, value),
      removeItem: name => storage.delete(name),
    },
    async fetch(url, options) {
      requests.push(url);
      if (url === '/api/setup/status') return { ok: true, json: async () => submitted ? recovery : { required: true } };
      if (url === '/api/setup/test-backend') {
        return { ok: true, json: async () => ({ ok: true, nodeCount: 200, packCompatibility: [] }) };
      }
      assert.equal(url, '/api/setup/complete');
      assert.equal(options.method, 'POST');
      assert.equal(JSON.parse(options.body).apiOnly, cloudOnly);
      assert.equal(storage.get('orange_setup_recovery_key'), key);
      submitted = true;
      throw new Error('Connection closed before the setup response arrived.');
    },
  };
  vm.runInNewContext(setupScript, context, { filename: 'setup.js' });
  await new Promise(setImmediate);
  await nodes.get('finish-setup').events.click();
  assert.ok(submitted, 'The setup attempt must actually submit before recovery.');
  assert.equal(requests.at(-1), '/api/setup/status');
  return { nodes, key, redirects, requests, storage };
}

for (const [cloudOnly, redirect] of [[true, '/admin?settings=keys'], [false, '/admin']]) {
  test(`a lost ${cloudOnly ? 'cloud-only' : 'ComfyUI'} setup response recovers to ${redirect}`, async () => {
    const { key, redirects, requests, storage } = await runSetup({ cloudOnly, recovery: { required: false, redirect } });
    assert.deepEqual(redirects, [redirect]);
    assert.equal(storage.get('orange_admin_key'), key);
    assert.equal(storage.has('orange_setup_recovery_key'), false);
    assert.equal(requests.includes('/api/setup/test-backend'), !cloudOnly);
  });
}

test('an incomplete setup stays on the setup page and can be retried', async () => {
  const { nodes, key, redirects, storage } = await runSetup({ cloudOnly: true, recovery: { required: true } });
  assert.deepEqual(redirects, []);
  assert.equal(storage.has('orange_admin_key'), false);
  assert.equal(storage.get('orange_setup_recovery_key'), key);
  assert.equal(nodes.get('finish-setup').disabled, false);
  assert.match(nodes.get('setup-result').textContent, /Connection closed/);
});
