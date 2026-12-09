const api = require('../../lib/api')
const RECHECK_MS = 40000
Page({
  data: { title: '', page: 1, pages: 1, error: '', loading: true, zoom: false },
  onLoad(o) {
    this.assetId = String(o.id || '')
    this.admin = o.review === '1'
    let title = o.title || '在线阅读'
    try { title = decodeURIComponent(title) } catch (_) {}
    this.setData({ title, review:this.admin, pages: Math.max(1, Number(o.pages) || 1) })
    wx.hideShareMenu()
  },
  onReady() {
    this.createSelectorQuery().select('#sheet').fields({ node:true, size:true }).exec(rows => {
      if (!rows[0] || !rows[0].node) { this.setData({ loading:false, error:'当前微信版本无法显示受限页图。' }); return }
      this.canvas = rows[0].node
      if (this.visible) this.drawPage()
    })
  },
  onShow() {
    this.visible = true
    if (wx.setVisualEffectOnCapture) wx.setVisualEffectOnCapture({ visualEffect:'hidden' })
    if (this.canvas) this.drawPage()
  },
  clear() {
    this.visible = false
    clearTimeout(this.refreshTimer)
    this.serial = (this.serial || 0) + 1
    if (this.canvas) { this.canvas.width = 1; this.canvas.height = 1 }
    this.setData({ loading: true })
  },
  onHide() { this.clear() },
  onUnload() { this.clear(); if (wx.setVisualEffectOnCapture) wx.setVisualEffectOnCapture({ visualEffect:'none' }) },
  async drawPage() {
    if (!this.canvas || !this.visible) return
    const serial = this.serial = (this.serial || 0) + 1
    clearTimeout(this.refreshTimer)
    this.canvas.width = 1
    this.setData({ loading:true, error:'' })
    this.refreshTimer = setTimeout(() => {
      if (this.visible && this.serial === serial) this.drawPage()
    }, RECHECK_MS)
    try {
      const data = await api.request((this.admin ? '/admin' : '') + '/assets/' + encodeURIComponent(this.assetId) + '/pages/' + this.data.page, 'GET', undefined, true)
      if (this.serial !== serial) return
      const image = this.canvas.createImage()
      await new Promise((resolve, reject) => {
        image.onload = resolve
        image.onerror = () => reject(new Error('无法解码页图，请重新加载。'))
        image.src = 'data:image/png;base64,' + wx.arrayBufferToBase64(data)
      })
      if (this.serial !== serial) return
      this.canvas.width = image.width
      this.canvas.height = image.height
      this.canvas.getContext('2d').drawImage(image, 0, 0)
    } catch (err) {
      if (serial === this.serial) { clearTimeout(this.refreshTimer); this.setData({ error: err.message }) }
    }
    finally { if (serial === this.serial) this.setData({ loading:false }) }
  },
  move(e) {
    const p = this.data.page + Number(e.currentTarget.dataset.step)
    if (p < 1 || p > this.data.pages || this.data.loading) return
    this.setData({ page:p }); this.drawPage()
  },
  zoom() { this.setData({ zoom: !this.data.zoom }) },
  async feedback(e) {
    const kind=e.currentTarget.dataset.kind
    try {
      if (!await api.confirm('提交使用反馈',kind==='applied' ? '确认您所在企业已实际应用本项成果？' : '确认本项成果对您有帮助？')) return
      await api.request('/assets/'+encodeURIComponent(this.assetId)+'/feedback','POST',{kind})
      wx.showToast({title:'已记录反馈',icon:'success'})
    } catch(err) {wx.showModal({title:'使用反馈',content:err.message,showCancel:false})}
  }
})
