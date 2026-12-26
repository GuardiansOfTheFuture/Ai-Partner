import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { chatStream } from '../mini-program/utils/ws.js';

function launch(wx) {
  let app;
  const code = readFileSync(new URL('../mini-program/app.js', import.meta.url), 'utf8');
  runInNewContext(code, { wx, App: config => { app = config; } });
  app.onLaunch();
  return app;
}

test('launch and a simultaneous request share one WeChat login, with no random device ID', async () => {
  const requests = [];
  const wx = {
    login: ({success}) => success({code: 'one-time-code'}),
    request: options => requests.push(options),
  };
  const app = launch(wx);
  const existing = app.doLogin();
  assert.equal(requests.length, 1);
  assert.match(requests[0].url, /\/auth\/login$/);
  assert.equal(JSON.stringify(requests[0].data), '{"code":"one-time-code"}');
  requests[0].success({statusCode: 200, data: {token: 'session'}});
  assert.equal(await existing, true);
  assert.equal(await app.doLogin(), true);
  assert.equal(requests.length, 1);
  assert.equal(app.globalData.token, 'session');
});

test('failed login ends cleanly, and the next attempt can fetch a fresh code', async () => {
  let attempts = 0;
  const wx = {
    login: ({success, fail}) => ++attempts === 1 ? fail() : success({code: 'fresh'}),
    request: ({success}) => success({statusCode: 200, data: {token: 'new'}}),
  };
  const app = launch(wx);
  assert.equal(await app.globalData.loginPromise, false);
  assert.equal(app.globalData.token, '');
  assert.equal(await app.doLogin(), true);
  assert.equal(attempts, 2);
});

test('a cancelled turn never reaches a new role and an expired session is not replayed', () => {
  const sockets = [], sent = [], events = [];
  const app = {globalData: {token: 'a', wsBase: 'wss://example.invalid'}};
  let role = 'mentor';
  globalThis.getApp = () => app;
  globalThis.wx = {
    getStorageSync: () => role,
    connectSocket() {
      const s = {
        readyState: 1, onOpen(cb) { this.open = cb; }, onMessage(cb) { this.receive = cb; },
        onClose(cb) { this.closed = cb; }, onError(cb) { this.error = cb; },
        send({data}) { sent.push(JSON.parse(data)); }, close() { this.closed(); },
      };
      sockets.push(s);
      return s;
    },
  };
  try {
    const cancel = chatStream('/记忆', e => events.push(e), 'old');
    sockets[0].open();
    cancel();
    role = 'sweet';
    chatStream('你好', e => events.push(e), '');
    sockets[1].open();
    sockets[0].receive({data: '{"type":"token","content":"old"}'});
    assert.deepEqual(events, []);
    assert.deepEqual(sent[1], {token: 'a', message: '你好', character_id: 'sweet', conversation_id: ''});
    sockets[1].receive({data: '{"type":"done"}'});
    chatStream('再见', e => events.push(e), 'new');
    sockets[1].receive({data: '{"type":"error","code":401}'});
    assert.equal(app.globalData.token, '');
    assert.equal(sent.length, 3);
    assert.deepEqual(events.map(e => e.type), ['done', 'error']);
  } finally {
    delete globalThis.getApp;
    delete globalThis.wx;
  }
});
