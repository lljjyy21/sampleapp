const api = require('../../lib/api')
Page({
  data:{ current:null,model:'',key:'',ticket:'',busy:false,error:'',lastChange:'' },
  onShow() { this.shown=true; this.load() },
  onHide() { this.forget() },
  onUnload() { this.forget() },
  forget() { this.shown=false; this.revision=(this.revision||0)+1; this.setData({key:'',ticket:'',error:''}) },
  async load() {
    this.setData({busy:true,error:'',ticket:'',key:''})
    try {
      const current=await api.request('/admin/model')
      if (!this.shown) return
      const updated = Number(current.updatedAt)
      const lastChange = updated ? new Date(updated < 1e12 ? updated * 1000 : updated).toLocaleString() : current.updatedAt || ''
      this.setData({current,model:current.model || '',lastChange})
    } catch(err) { if(this.shown) api.failed(this,err) } finally { if(this.shown) this.setData({busy:false}) }
  },
  edit(e) {
    this.revision=(this.revision||0)+1
    this.setData({[e.currentTarget.dataset.key]:e.detail.value,ticket:'',error:''})
  },
  async test() {
    if (this.data.busy || !this.data.current) return
    const { model,key,current }=this.data
    if (!model.trim() || (!current.hasKey && !key.trim())) { this.setData({error:'首次配置需同时填写模型标识和密钥。'}); return }
    this.setData({busy:true,ticket:'',error:''})
    const revision=this.revision
    try {
      const payload={model:model.trim(),version:current.version}
      if (key.trim()) payload.key=key.trim()
      const r=await api.request('/admin/model/test','POST',payload)
      if (this.shown && this.revision===revision) {
        if (!r.ticket) throw new Error('连接测试未取得凭证，请重新测试。')
        this.setData({ticket:r.ticket,key:''})
      }
    } catch(err) { if(this.shown) api.failed(this,err) } finally { if(this.shown) this.setData({busy:false}) }
  },
  async activate() {
    if (!this.data.ticket || this.data.busy) return
    this.setData({busy:true,error:''})
    try {
      if (!await api.confirm('启用已测试的配置','启用后，新发起的问答将使用该模型。','确认启用')) return
      await api.request('/admin/model','POST',{ticket:this.data.ticket})
      if (!this.shown) return
      wx.showToast({title:'配置已启用',icon:'success'})
      await this.load()
    } catch(err) { if(this.shown) { this.setData({ticket:''});api.failed(this,err) } } finally { if(this.shown) this.setData({busy:false}) }
  }
})