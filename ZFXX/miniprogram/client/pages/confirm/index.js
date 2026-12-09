const api = require('../../lib/api')
const validCode = /^[A-HJ-NP-Z2-9]{8}$/

function normalize(value) {
  return String(value || '').replace(/[\s-]/g,'').toUpperCase()
}

Page({
  data: { user:null, displayCode:'', request:null, expiry:'', totp:'', busy:false, error:'' },
  onLoad(options) {
    const displayCode=normalize(options.displayCode)
    if(validCode.test(displayCode)) this.setData({displayCode})
  },
  onShow() { this.visible=true; this.refresh() },
  onHide() { this.visible=false; this.resetInspection() },
  onUnload() { this.onHide() },
  refresh() { this.setData({user:getApp().globalData.user}) },
  resetInspection() {
    this.sequence=(this.sequence || 0)+1
    this.setData({request:null,expiry:'',totp:'',busy:false,error:''})
  },
  edit(e) {
    const displayCode=normalize(e.detail.value)
    this.resetInspection()
    this.setData({displayCode})
    return displayCode
  },
  otp(e) { this.setData({totp:e.detail.value}) },
  async inspect() {
    if(this.data.busy || !getApp().globalData.user) return
    const displayCode=this.data.displayCode
    if(!validCode.test(displayCode)) {this.setData({error:'请输入 App 或网页显示的 8 位登录确认码。'});return}
    this.resetInspection()
    const sequence=this.sequence
    this.setData({busy:true})
    try {
      const result=await api.request('/auth/wechat/inspect','POST',{displayCode})
      if(sequence!==this.sequence || !this.visible) return
      if(normalize(result.displayCode)!==displayCode || !result.clientLabel || !Number.isFinite(result.expiresAt)) {
        throw new Error('登录请求信息不完整，请返回发起端重新获取确认码。')
      }
      this.setData({request:{displayCode,clientLabel:result.clientLabel,expiresAt:result.expiresAt,
        agreementVersion:result.agreementVersion,requiresTotp:Boolean(result.requiresTotp)},
        expiry:new Date(result.expiresAt*1000).toLocaleTimeString()})
    } catch(err) {if(sequence===this.sequence) api.failed(this,err)}
    finally {if(sequence===this.sequence) this.setData({busy:false})}
  },
  async approve() {
    const inspected=this.data.request
    if(!getApp().globalData.user || !inspected || inspected.displayCode!==this.data.displayCode || this.data.busy) return
    if(Date.now()>=inspected.expiresAt*1000) {
      this.resetInspection();this.setData({error:'确认码已过期，请返回发起端获取新码。'});return
    }
    const payload={displayCode:inspected.displayCode,confirmed:true}
    if(inspected.requiresTotp) {
      if(!/^\d{6}$/.test(this.data.totp)) {this.setData({error:'请输入验证器尚未使用的 6 位动态验证码。'});return}
      payload.totp=this.data.totp
    }
    const sequence=this.sequence
    this.setData({busy:true,error:''})
    try {
      await api.request('/auth/wechat/approve','POST',payload)
      if(sequence!==this.sequence || !this.visible) return
      this.resetInspection()
      this.setData({displayCode:''})
      wx.showModal({title:'登录已确认',content:'请返回刚才发起登录的 App 或网页，继续使用会员服务。',showCancel:false,success:()=>this.back()})
    } catch(err) {
      if(sequence!==this.sequence) return
      if([401,404,409,410].includes(err.status)) this.resetInspection()
      api.failed(this,err)
    } finally { if(sequence===this.sequence) this.setData({busy:false,totp:''}) }
  },
  back() {
    if(getCurrentPages().length>1) wx.navigateBack({delta:1})
    else wx.switchTab({url:'/pages/me/index'})
  }
})