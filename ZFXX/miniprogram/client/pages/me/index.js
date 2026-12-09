const api = require('../../lib/api')
Page({
  data: { user:null, admin:false, settingsOpen:false, stats:null, error:'' },
  onShow() { this.refresh() },
  async refresh() {
    const generation=this.generation=(this.generation || 0)+1
    this.setData({ user:getApp().globalData.user, stats:null, error:'' })
    if (!this.data.user) return
    try {
      const user = await api.request('/me')
      if (generation!==this.generation) return
      getApp().globalData.user = user
      this.setData({ user,admin:Array.isArray(user.permissions) && user.permissions.length > 0 })
      const [own,saved,feedback]=await Promise.all([api.request('/assets/mine'),
        user.qualified ? api.request('/favorites') : null,user.qualified ? api.request('/feedback/mine') : null])
      if(generation===this.generation) this.setData({stats:{
        shared:own.items.filter(a=>a.status==='published' && (!a.expiresAt || a.expiresAt*1000>Date.now())).length,
        saved:saved ? saved.items.length : null,helpful:feedback ? feedback.items.reduce((total,a)=>total+Number(a.helpful || 0),0) : null
      }})
    } catch (err) { if(generation===this.generation) api.failed(this,err) }
  },
  onHide() { this.generation=(this.generation || 0)+1 },
  toggleSettings() { this.setData({settingsOpen:!this.data.settingsOpen}) },
  records(e) {
    const kind=e.currentTarget.dataset.kind
    if(!this.data.user.qualified && ['favorites','feedback'].includes(kind)){
      wx.showModal({title:'共享资格待开通',content:'共享资格获批后可以查看收藏和使用反馈。贡献审核进度可在「我的贡献记录」查看。',showCancel:false});return
    }
    wx.navigateTo({url:'/pages/records/index?kind='+kind})
  },
  policy(e) { api.policy(e.currentTarget.dataset.kind) },
  confirmLogin() { wx.navigateTo({url:'/pages/confirm/index'}) },
  admin() { wx.navigateTo({url:'/pages/admin/index'}) },
  async logout() {
    if (!await api.confirm('退出登录','结束本次会员会话。','退出')) return
    try {
      await api.request('/auth/logout','POST',{})
      getApp().setSession('',null)
      this.onHide()
      this.setData({ user:null,admin:false,error:'',settingsOpen:false,stats:null })
    } catch (err) { api.failed(this,err) }
  }
})
