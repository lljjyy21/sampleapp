const api = require('../../lib/api')
const reading = require('../../lib/reading')
const definitions = { ledger:['积分明细','/ledger'], mine:['我的贡献','/assets/mine'], confirmations:['企业授权确认','/assets/confirmations'],
  favorites:['我的收藏','/favorites'],feedback:['贡献使用反馈','/feedback/mine'],sessions:['登录会话','/sessions'],agreements:['我的签约记录','/agreements/mine'] }
const names = {pending:'待审核',published:'已发布',rejected:'已退回',withdrawn:'已撤回',awaiting_representative:'待企业确认'}

Page({
  data:{ kind:'mine',title:'',items:[],ledgerFilter:'all',ledgerRows:[],ledgerFilters:[{key:'all',name:'全部'},{key:'income',name:'收入'},{key:'expense',name:'支出'}],earned:0,spent:0,balance:0,error:'',loading:false,busy:false },
  onLoad(o) {
    const kind = Object.prototype.hasOwnProperty.call(definitions,o.kind) ? o.kind : 'mine'
    this.setData({kind,title:definitions[kind][0]})
    wx.setNavigationBarTitle({title:definitions[kind][0]})
  },
  onShow() { this.load() },
  onHide() { this.seq=(this.seq||0)+1; this.fullText={}; this.setData({items:[],ledgerRows:[],earned:0,spent:0,balance:0,excerpt:'',expanded:''}) },
  reviewContent(e) {
    const id=e.currentTarget.dataset.id
    const start=Number(e.currentTarget.dataset.start || 0)
    const text=this.fullText[id] || ''
    this.setData({expanded:id,excerpt:text.slice(start,start+2000),next:start+2000<text.length ? start+2000 : -1,prev:start>=2000 ? start-2000 : -1})
  },
  async load() {
    const seq=this.seq=(this.seq||0)+1
    this.fullText={}
    this.setData({loading:true,error:'',items:[],excerpt:'',expanded:''})
    try {
      const r = await api.request(definitions[this.data.kind][1])
      if (seq!==this.seq) return
      const items=r.items.map(item=>{
        this.fullText[item.id]=item.content || ''
        const row=Object.assign({},item,{statusName:names[item.status] || item.status,
          issued:item.createdAt ? new Date(item.createdAt*1000).toLocaleString() : '',
          expiry:item.expiresAt ? new Date(item.expiresAt*1000).toLocaleString() : ''})
        delete row.content
        if(this.data.kind==='agreements'){
          this.fullText[item.id]=item.text || ''
          this.fullText[item.id+'-privacy']=item.privacy || ''
          row.signatureDate=item.signedAt ? new Date(item.signedAt*1000).toLocaleString() : ''
          delete row.text
          delete row.privacy
        }
        return row
      })
      if(this.data.kind==='ledger'){
        const earned=items.reduce((total,i)=>total+Math.max(0,i.delta),0)
        const spent=items.reduce((total,i)=>total-Math.min(0,i.delta),0)
        this.setData({items,earned,spent,balance:earned-spent,ledgerRows:this.filtered(items,this.data.ledgerFilter)})
      }else this.setData({items})
    } catch (err) { if (seq===this.seq) api.failed(this,err) } finally { if(seq===this.seq) this.setData({loading:false}) }
  },
  filtered(items,filter){return items.filter(i=>filter==='all'||(filter==='income'?i.delta>0:i.delta<0))},
  filterLedger(e){
    const f=e.currentTarget.dataset.key
    if(['all','income','expense'].includes(f))this.setData({ledgerFilter:f,ledgerRows:this.filtered(this.data.items,f)})
  },
  async readFavorite(e) {
    try { await reading.open(e.currentTarget.dataset.id,e.currentTarget.dataset.title,Boolean(getApp().globalData.user && getApp().globalData.user.qualified)) }
    catch(err) {api.failed(this,err)}
  },
  async unfavorite(e) {
    try {
      await api.request('/assets/'+encodeURIComponent(e.currentTarget.dataset.id)+'/favorite','POST',{saved:false})
      await this.load()
    } catch(err) {api.failed(this,err)}
  },
  async revoke(e) {
    try {
      if(!await api.confirm('结束登录会话','该会话须重新验证身份才能继续使用。')) return
      await api.request('/sessions/'+encodeURIComponent(e.currentTarget.dataset.id)+'/revoke','POST',{})
      if(e.currentTarget.dataset.current) {getApp().setSession('',null);wx.switchTab({url:'/pages/me/index'})}
      else await this.load()
    } catch(err) {api.failed(this,err)}
  },
  resubmit(e) {
    const app=getApp().globalData
    if (!app.user) return
    app.editSubmission={owner:app.user.id,id:e.currentTarget.dataset.id}
    wx.switchTab({url:'/pages/share/index'})
  },
  async act(e) {
    if (this.data.busy) return
    const confirmRep = this.data.kind === 'confirmations'
    this.setData({busy:true,error:''})
    try {
      if (!await api.confirm(confirmRep ? '企业代表确认授权' : '撤回成果',confirmRep ? '确认本企业对所列成果享有权利，并授权平台在指定范围内进行 AI 辅助审核及发布后的共享。' : '撤回将停止此项成果的新阅读、检索与引用。',confirmRep ? '确认授权' : '确认撤回')) return
      await api.request('/assets/' + encodeURIComponent(e.currentTarget.dataset.id) + (confirmRep ? '/confirm' : '/withdraw'),'POST',confirmRep ? {confirmed:true,revision:e.currentTarget.dataset.revision} : {})
      await this.load()
    } catch (err) { api.failed(this,err) } finally { this.setData({busy:false}) }
  }
})
