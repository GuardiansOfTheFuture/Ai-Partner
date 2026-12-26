/** Each socket has at most one active turn. Never distribute a token to multiple pages. */
let socket = null;
let pending = null;

export function chatStream(message, onEvent, convId) {
  if (pending) {
    onEvent({ type: 'error', content: '请等上条消息完成' });
    return () => {};
  }

  const app = getApp();
  const data = JSON.stringify({
    token: app.globalData.token,
    message,
    character_id: wx.getStorageSync('character_id') || 'sweet',
    conversation_id: convId || '',
  });
  const turn = { onEvent };
  pending = turn;

  function stop() {
    if (pending !== turn) return;
    pending = null;
    const old = socket;
    socket = null;
    old?.close({});
  }

  function failed() {
    if (pending !== turn) return;
    stop();
    onEvent({ type: 'error', content: '连接已中断，请检查会话后重试' });
  }

  function send() {
    if (pending === turn) socket.send({ data, fail: failed });
  }

  if (socket?.readyState === 1) {
    send();
    return stop;
  }

  try {
    const current = wx.connectSocket({
      url: app.globalData.wsBase + '/ws/v1/gf/chat',
      timeout: 10000,
      complete() {},
    });
    socket = current;
    current.onOpen(send);
    current.onMessage((res) => {
      if (socket !== current || !pending) return;
      let event;
      try { event = JSON.parse(res.data); }
      catch { event = { type: 'error', content: '无法读取服务端消息' }; }
      const { onEvent: receive } = pending;
      if (event.type === 'done' || event.type === 'error') pending = null;
      if (event.code === 401) app.globalData.token = '';
      receive(event);
    });
    function disconnected() {
      if (socket !== current) return;
      socket = null;
      const interrupted = pending;
      pending = null;
      interrupted?.onEvent({ type: 'error', content: '连接已中断，请检查会话后重试' });
    }
    current.onError(disconnected);
    current.onClose(disconnected);
  } catch {
    failed();
  }
  return stop;
}
