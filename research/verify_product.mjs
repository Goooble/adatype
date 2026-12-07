// Run against a fresh local app and Chromium tab, with a disposable API database.
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';

const app = process.argv[2] ?? 'http://127.0.0.1:5191/';
const practiceUrl = new URL(app);
practiceUrl.searchParams.set('view', 'practice');
const devtools = process.argv[3] ?? 'http://127.0.0.1:9291';
const tabs = await (await fetch(`${devtools}/json/list`)).json();
const tab = tabs.find(({ type, url }) => type === 'page' && (url === app || url === 'about:blank'));
assert(tab, 'Open the local app or an about:blank tab in the test browser.');
const socket = new WebSocket(tab.webSocketDebuggerUrl);
await once(socket, 'open');
let id = 0;
const pending = new Map();
socket.addEventListener('message', ({ data }) => {
  const reply = JSON.parse(data);
  pending.get(reply.id)?.(reply);
});

function command(method, params) {
  const request = { id: ++id, method, params };
  return new Promise((resolve, reject) => {
    pending.set(request.id, reply => {
      pending.delete(request.id);
      if (reply.error) reject(Error(reply.error.message));
      else resolve(reply.result);
    });
    socket.send(JSON.stringify(request));
  });
}

async function evaluate(expression) {
  const { result, exceptionDetails } = await command('Runtime.evaluate', { expression, returnByValue: true });
  assert(!exceptionDetails, exceptionDetails?.exception?.description ?? expression);
  return result.value;
}

async function waitFor(expression) {
  for (let i = 0; i < 100; i++) {
    if (await evaluate(expression).catch(() => false)) return;
    await delay(50);
  }
  throw new Error(`Browser check timed out: ${expression}`);
}

async function click(label) {
  const search = JSON.stringify(label);
  await waitFor(`[...document.querySelectorAll('button, summary')].some(node =>
    node.textContent.trim() === ${search} && !node.disabled)`);
  assert(await evaluate(`(() => {
    const control = [...document.querySelectorAll('button, summary')].find(node =>
      node.textContent.trim() === ${search} && !node.disabled);
    if (!control) return false;
    control.click();
    return true;
  })()`), `Missing enabled control: ${label}`);
}

async function type(text) {
  await evaluate('document.querySelector("#typing").focus()');
  await command('Input.insertText', { text });
}

async function fillPrompt() {
  const prompt = await evaluate('document.querySelector("#prompt-text").textContent');
  await type(prompt);
}

async function finish() {
  await click('Finish attempt');
  await waitFor('document.body.innerText.includes("Attempt complete")');
}

try {
  await command('Page.navigate', { url: practiceUrl.href });
  await waitFor('Boolean(document.querySelector("#typing"))');
  assert.equal(await evaluate('localStorage.getItem("adatype-profile")'), null, 'Use a fresh browser profile');
  await fillPrompt();
  await finish();
  await click('How your scores are calculated');
  await waitFor('document.body.innerText.includes("full prompt")');
  await click('Progress');
  await waitFor('document.body.innerText.includes("No assistance applied")');
  console.log('Guest scoring and metric explanation passed');

  await click('Practice');
  await click('Enable local profile');
  await waitFor('document.body.innerText.includes("Delete profile")');
  const profile = await evaluate('localStorage.getItem("adatype-profile")');
  assert(profile);
  for (let attempt = 0; attempt < 3; attempt++) {
    await fillPrompt();
    await finish();
    await waitFor('document.body.innerText.includes("Attempt saved.")');
    await click('Next phrase');
    await waitFor('!document.querySelector("#typing").readOnly && !document.querySelector("#typing").value');
  }
  await click('Why this phrase?');
  await waitFor('document.body.innerText.includes("3 eligible attempts")');
  const previousPage = await evaluate('performance.timeOrigin');
  await command('Page.reload', {});
  await waitFor(`performance.timeOrigin !== ${previousPage} && Boolean(document.querySelector("#typing"))`);
  await click('Progress');
  await waitFor('document.body.innerText.includes("4 saved attempts")');
  assert.equal(await command('Runtime.evaluate', {
    expression: `fetch('/api/v1/profiles/${profile}/progress').then(r => r.json()).then(rows => rows.length)`,
    awaitPromise: true, returnByValue: true,
  }).then(res => res.result.value), 3);
  console.log('Profile calibration, live recommendation evidence and persisted progress passed');

  await click('Free typing');
  await evaluate(`(() => {
    const select = document.querySelector('#assistance');
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(select, 'suggest');
    select.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await type('teh ');
  await waitFor('document.body.innerText.includes("Use “the”")');
  await click('Why this correction?');
  await waitFor('document.body.innerText.includes("runner-up")');
  await click('Use “the”');
  await waitFor('document.querySelector("#typing").value === "the "');
  await click('Undo correction to “the”');
  await waitFor('document.querySelector("#typing").value === "teh "');
  console.log('Correction explanation, apply and undo passed');

  // Accept the prompt in this disposable browser, then check the real deletion path.
  await evaluate('window.confirm = () => true');
  await click('Delete profile');
  await waitFor('localStorage.getItem("adatype-profile") === null');
  const status = await command('Runtime.evaluate', {
    expression: `fetch('/api/v1/profiles/${profile}/progress').then(r => r.status)`,
    awaitPromise: true, returnByValue: true,
  });
  assert.equal(status.result.value, 404);
  console.log('Profile deletion and API cleanup passed');
} finally {
  socket.close();
}
