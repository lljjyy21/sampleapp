const api = require('../../lib/api')
Page({
  data: { kind: '', title: '', body: '', version: '', contact: '', error: '', loading: true },
  onLoad(options) {
    const privatePage = options.kind === 'privacy'
    const title = privatePage ? '隐私政策' : '会员使用协议'
    this.setData({ kind: privatePage ? 'privacy' : 'agreement', title })
    wx.setNavigationBarTitle({ title })
    this.load()
  },
  async load() {
    this.setData({ loading:true, error:'' })
    try {
      const p = await api.request('/agreement')
      if (p.published===false) throw new Error('正式协议尚未发布。您可以返回首页阅读免费示例。')
      this.setData({ body: this.data.kind === 'privacy' ? p.privacy : p.text, version: p.version, contact: p.contact || '' })
    } catch (err) { this.setData({ error: err.message }) } finally { this.setData({ loading:false }) }
  }
})
