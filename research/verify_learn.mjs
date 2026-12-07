// Verify the guided typing journey in a disposable Chromium profile and local API database.
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';

const app = process.argv[2] ?? 'http://127.0.0.1:5191/';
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
  await evaluate('document.querySelector("#learn-input").focus()');
  await command('Input.insertText', { text });
}

async function documentState(profile) {
  const response = await command('Runtime.evaluate', {
    expression: `fetch('/api/v1/profiles/${profile}/curriculum').then(r => r.json())`,
    awaitPromise: true, returnByValue: true,
  });
  return response.result.value;
}

async function finishPrompt(label) {
  const target = await evaluate('document.querySelector("#learn-target").textContent.trim()');
  await type(target);
  await click(label);
  return target;
}

try {
  await command('Page.navigate', { url: app });
  await waitFor('Boolean(document.querySelector("#learn-keys"))');
  assert.equal(await evaluate('localStorage.getItem("adatype-profile")'), null, 'Use a fresh browser profile');
  await click('F J');
  for (const selected of ['true', 'false']) {
    await evaluate('document.querySelector(".key-picker button[aria-label=K]").click()');
    await waitFor(`document.querySelector(".key-picker button[aria-label=K]").getAttribute("aria-pressed") === "${selected}"`);
  }
  await click('Enable local learning and start');
  await waitFor('Boolean(document.querySelector("#learn-target"))');
  const profile = await evaluate('localStorage.getItem("adatype-profile")');
  assert(profile);
  assert(await evaluate('document.body.innerText.includes("Why this drill?")'));
  let state = await documentState(profile);
  assert.equal(state.lesson.stage, 'locate');
  assert.equal(state.attempts, 0);
  const reasons = [state.lesson.reason];
  const first = await finishPrompt('Finish drill');
  await waitFor('document.body.innerText.includes("1 recorded drill")');
  await click('Model estimate');
  await waitFor("[...document.querySelectorAll('.heat-keys button')].some(key => key.getAttribute('aria-label') === 'F. 80%')");
  await evaluate("[...document.querySelectorAll('.heat-keys button')].find(key => key.getAttribute('aria-label').startsWith('F.')).click()");
  await waitFor('document.body.innerText.includes("6 of 6 observed positions correct")');
  await click('Practice volume');
  await waitFor("[...document.querySelectorAll('.heat-keys button')].some(key => key.getAttribute('aria-label') === 'F. 6 observations')");
  await click('Next drill');
  await waitFor('Boolean(document.querySelector("#learn-target"))');
  state = await documentState(profile);
  assert.notEqual(state.lesson.text, first);
  reasons.push(state.lesson.reason);
  assert.notEqual(reasons[0], reasons[1]);
  await finishPrompt('Finish drill');
  await waitFor('document.body.innerText.includes("2 recorded drills")');
  await click('Next drill');
  await waitFor('Boolean(document.querySelector("#learn-target"))');
  state = await documentState(profile);
  assert.equal(state.lesson.stage, 'combine');
  assert(await evaluate('document.body.innerText.includes("Why this drill?")'));
  const before = state.key_evidence;
  await click('Skip drill');
  await waitFor('document.body.innerText.includes("Skipping leaves")');
  await click('Try a transfer check');
  await waitFor('document.body.innerText.includes("Why this check?")');
  const probe = await finishPrompt('Finish check');
  await waitFor('document.body.innerText.includes("Transfer check result")');
  state = await documentState(profile);
  assert.equal(state.probes, 1);
  assert.equal(state.attempts, 2);
  assert.deepEqual(state.key_evidence, before);
  await waitFor('Boolean(document.querySelector(".transfer-bars [aria-pressed=true]"))');
  await command('Emulation.setDeviceMetricsOverride', { width: 320, height: 800, deviceScaleFactor: 1, mobile: false });
  assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'));
  const origin = await evaluate('performance.timeOrigin');
  await command('Page.reload', {});
  await waitFor(`performance.timeOrigin !== ${origin} && document.body.innerText.includes("2 recorded drills")`);
  await click('Try a transfer check');
  await waitFor('Boolean(document.querySelector("#learn-target"))');
  assert.notEqual(await evaluate('document.querySelector("#learn-target").textContent.trim()'), probe);
  console.log('Learn onboarding, changing rationale, progression, transfer isolation, and persistence passed');
} finally {
  socket.close();
}
