// ── AI 女友 · 生产环境 ──
App({
  globalData: {
    apiBase: 'https://ai-backend-261153-4-1436055608.sh.run.tcloudbase.com',
    wsBase: 'wss://ai-backend-261153-4-1436055608.sh.run.tcloudbase.com',
    token: '',
    loginPromise: null,
  },

  onLaunch() {
    this.doLogin();
  },

  doLogin() {
    const state = this.globalData;
    if (state.token) return Promise.resolve(true);
    if (state.loginPromise) return state.loginPromise;
    // Only the server can exchange a short-lived WeChat code for a stable openid.
    state.loginPromise = new Promise((resolve) => {
      wx.login({
        timeout: 10000,
        success: ({ code }) => {
          if (!code) return resolve(false);
          wx.request({
            method: 'POST',
            url: state.apiBase + '/api/v1/auth/login',
            data: { code },
            timeout: 10000,
            success: ({ statusCode, data }) => {
              if (statusCode !== 200 || !data?.token) return resolve(false);
              state.token = data.token;
              resolve(true);
            },
            fail: () => resolve(false),
          });
        },
        fail: () => resolve(false),
      });
    }).finally(() => {
      state.loginPromise = null;
    });
    return state.loginPromise;
  },
});
