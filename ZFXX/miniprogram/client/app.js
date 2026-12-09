App({
  globalData: { token: '', user: null, policy: null },
  setSession(token, user) {
    this.globalData.token = token || ''
    this.globalData.user = user || null
  }
})
