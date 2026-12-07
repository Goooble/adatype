// Run against a local AdaType tab in Chromium with remote debugging enabled.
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

function key(type, value, autoRepeat = false) {
  const letter = /^[a-z]$/i.test(value);
  return command('Input.dispatchKeyEvent', {
    type, key: value, autoRepeat,
    code: letter ? `Key${value.toUpperCase()}` : value === ' ' ? 'Space' : value,
    ...(type === 'keyDown' && value.length === 1 ? { text: value } : {}),
    ...(value === 'Backspace' ? { windowsVirtualKeyCode: 8 } : {}),
  });
}

async function press(value) {
  await key('keyDown', value);
  await key('keyUp', value);
}

async function check(setting, label, keys, expected) {
  await evaluate(`(() => {
    const toggle = document.querySelector('[aria-describedby="repeat-help"]');
    if (toggle.checked !== ${setting}) toggle.click();
    const field = document.querySelector('#typing');
    field.focus();
    field.select();
  })()`);
  // Use Chromium's default editing action to clear the React-controlled field.
  await press('Backspace');
  await keys();
  assert.equal(await evaluate('document.querySelector("#typing").value'), expected, label);
  console.log(label, JSON.stringify(expected));
}

async function hold(value) {
  await key('keyDown', value);
  await key('keyDown', value, true);
  await key('keyDown', value, true);
  await key('keyUp', value);
}

try {
  await command('Page.navigate', { url: practiceUrl.href });
  for (let attempt = 0; attempt < 50; attempt++) {
    if (await evaluate('Boolean(document.querySelector("#typing"))')) break;
    await delay(100);
  }
  assert(await evaluate('Boolean(document.querySelector("#typing"))'), 'Typing field did not load.');
  await evaluate(`(() => {
    const options = document.querySelector('#assistance');
    options.value = 'off';
    options.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  await check(false, 'Filter off, held repeat', () => hold('t'), 'ttt');
  await check(true, 'Filter on, unintended held repeat', () => hold('t'), 't');
  await check(true, 'Filter on, intentional separate double letter', async () => {
    for (const value of 'letter') await press(value);
  }, 'letter');
  await check(true, 'Filter on, separate strikes that could also be bounce', async () => {
    await press('t');
    await press('t');
  }, 'tt');
  await check(true, 'Filter on, intentional held uppercase repeat is still suppressed', () => hold('T'), 'T');
  await check(true, 'Filter on, held spaces are preserved', () => hold(' '), '   ');
  await check(true, 'Filter on, held Backspace keeps deleting', async () => {
    for (const value of 'abcd') await press(value);
    await hold('Backspace');
  }, 'a');
} finally {
  socket.close();
}
