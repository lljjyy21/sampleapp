const api = require('../../lib/api')
const sections = [
  { key:'review',title:'内容审核',path:'/admin/pending' },
  { key:'published',permission:'review',title:'已发布成果',path:'/admin/published' },
  { key:'audit',permission:'review',title:'审核流水',path:'/admin/audit' },
  { key:'qualify',title:'资格审批',path:'/admin/members' },
  { key:'grant',title:'积分发放',path:'/admin/grants' },
  { key:'model',title:'模型配置' }
]
const blankRoster = () => ({ phone:'', name:'', organization:'', approvalRef:'' })
const auditActions = { published:'批准发布', rejected:'审核退回', withdraw:'撤回成果', 'ai-review':'AI 辅助审核', 'confirm-enterprise-rights':'企业授权确认','register-approved-member':'登记名单',qualify:'批准资格','suspend-qualification':'暂停资格','renew-ready':'确认续期名单',disable:'停用成员',enable:'恢复成员','propose-grant':'申请发分','approve-grant':'复核入账','model-test-ok':'模型测试通过','enable-model':'启用模型','model-test-failed':'模型测试失败','model-save-failed':'模型启用失败' }
Page({
  data:{sections:[],active:'',items:[],roster:blankRoster(),rosterOpen:false,rosterError:'',error:'',loading:false,busy:false,memberId:'',amount:'',reason:'',me:'',query:'',offset:0,hasMore:false},
  onHide() { this.seq=(this.seq||0)+1; this.setData({items:[],sections:[],active:'',error:'',roster:blankRoster(),rosterOpen:false,rosterError:''}) },
  async onShow() {
    try {
      const user = await api.request('/me')
      const allowed = sections.filter(s => (user.permissions || []).includes(s.permission || s.key))
      const active = allowed.some(s => s.key === this.data.active) ? this.data.active : (allowed[0] || {}).key
      this.setData({sections:allowed,active:active || '',me:user.id})
      if (active) await this.load()
      else this.setData({error:'当前账号没有联盟管理权限。'})
    } catch (err) { api.failed(this,err) }
  },
  change(e) {
    const active=e.currentTarget.dataset.key
    if (!this.data.sections.some(s=>s.key===active)) return
    this.setData({active,items:[],error:'',query:'',offset:0,hasMore:false}); this.load()
  },
  async load() {
    const seq = this.seq = (this.seq || 0) + 1
    const section = this.data.sections.find(s => s.key === this.data.active)
    this.setData({loading:true,error:'',items:[]})
    try {
      if (!section || !section.path) return
      const r = await api.request(section.key==='published'?section.path+'?q='+encodeURIComponent(this.data.query.trim())+'&offset='+this.data.offset:section.path)
      if (seq !== this.seq) return
      const items = (r.items || []).map(item => section.key === 'audit' ? Object.assign({},item,{
        actionName:auditActions[item.action] || item.action,
        occurredAt:item.created ? new Date(item.created*1000).toLocaleString() : ''
      }) : Object.assign({},item,{expiry:item.expiresAt?new Date(item.expiresAt*1000).toLocaleDateString():'',canManage:item.role==='member'&&!(item.permissions||[]).length&&item.id!==this.data.me}))
      this.setData({items,hasMore:!!r.hasMore})
    } catch (err) { if (seq === this.seq) api.failed(this,err) } finally { if (seq === this.seq) this.setData({loading:false}) }
  },
  updateQuery(e) { this.setData({query:e.detail.value,offset:0}) },
  searchPublished() { this.setData({offset:0});this.load() },
  paginate(e) { this.setData({offset:Math.max(0,this.data.offset+Number(e.currentTarget.dataset.step))});this.load() },
  edit(e) { this.proposalId=''; this.setData({[e.currentTarget.dataset.key]:e.detail.value}) },
  toggleRoster() { this.setData({rosterOpen:!this.data.rosterOpen,rosterError:''}) },
  rosterEdit(e) { this.setData({['roster.'+e.currentTarget.dataset.key]:e.detail.value,rosterError:''}) },
  async addMember() {
    if (this.data.busy || this.data.active!=='qualify' || !this.data.sections.some(s=>s.key==='qualify')) return
    const form=this.data.roster
    const phone=form.phone.trim()
    const name=form.name.trim()
    const approvalRef=form.approvalRef.trim()
    if (!/^1[3-9]\d{9}$/.test(phone) || !name || !approvalRef) {
      this.setData({rosterError:'请填写协会批准的实名姓名、11 位大陆手机号和批准依据编号。'}); return
    }
    this.setData({busy:true,rosterError:''})
    try {
      const masked=phone.slice(0,3)+'****'+phone.slice(-4)
      if (!await api.confirm('录入协会名单','将 '+name+'（'+masked+'）登记为待本人开通的名单成员。','确认录入')) return
      await api.request('/admin/members','POST',{phone,name,organization:form.organization.trim(),approvalRef})
      this.setData({roster:blankRoster(),rosterOpen:false})
      wx.showToast({title:'名单已录入',icon:'success'})
      await this.load()
    } catch(err) { this.setData({rosterError:err.message || '名单录入失败，请重试。'}) }
    finally { this.setData({busy:false}) }
  },
  model() { wx.navigateTo({url:'/pages/model/index'}) },
  preview(e) {
    const {id,title,pages} = e.currentTarget.dataset
    wx.navigateTo({ url:'/pages/reader/index?review=1&id=' + encodeURIComponent(id) + '&title=' + encodeURIComponent(title) + '&pages=' + pages })
  },
  async action(e) {
    if (this.data.busy) return
    const {task,id,title} = e.currentTarget.dataset
    const asset = '/admin/assets/' + encodeURIComponent(id || '')
    let path, body, message
    this.setData({busy:true,error:''})
    try {
      if (task === 'analyze') { path=asset + '/analyze'; body={}; message='对本项内容执行 AI 辅助审核。' }
      else if (task === 'pass' || task === 'reject') { path=asset+'/review';body={approve:task==='pass',revision:e.currentTarget.dataset.revision};
        if (!body.approve) {
          const result=await new Promise((resolve,reject)=>wx.showModal({title:'退回原因',editable:true,placeholderText:'告诉投稿人需要修改什么',confirmText:'继续',success:resolve,fail:reject}))
          if (!result.confirm) return
          body.reason=(result.content || '').trim()
          if (!body.reason || body.reason.length>500) throw new Error('请填写 1 至 500 字的退回原因。')
        }
        message=(body.approve ? '确认审核通过并发布' : '确认退回') + '《' + title + '》？' }
      else if (task === 'qualify') { path='/admin/members/'+encodeURIComponent(id)+'/qualify';body={qualified:true};message='将共享资格授予 '+title+'（'+id+'）？' }
      else if (task === 'suspend') {path='/admin/members/'+encodeURIComponent(id)+'/qualify';body={qualified:false};message='暂停 '+title+' 的共享资格，停止付费问答与阅读？'}
      else if (['renew-ready','disable','enable'].includes(task)) {path='/admin/members/'+encodeURIComponent(id)+'/status';body={action:task};message=title+'：'+({'renew-ready':'确认新周期名单，成员仍须本人续签。',disable:'停用成员并撤销会话、验证码和资格。',enable:'恢复准入，须本人重新登录及审批资格。'}[task])}
      else if (task === 'withdraw') {path='/assets/'+encodeURIComponent(id)+'/withdraw';body={};message='撤回《'+title+'》后将停止新的检索、阅读及引用。'}
      else if (task === 'approveGrant') { path='/admin/grants/'+encodeURIComponent(id)+'/approve';body={};message='复核通过后，这笔积分将记入领取人的账户。' }
      else if (task === 'grant') {
        const {memberId,amount,reason}=this.data
        if (!memberId.trim() || !/^\d+$/.test(amount) || Number(amount)<1 || !reason.trim()) throw new Error('请填写会员编号、正整数积分和发放事由。')
        this.proposalId=this.proposalId || api.requestId()
        path='/admin/grants';body={memberId:memberId.trim(),amount:Number(amount),reason:reason.trim(),requestId:this.proposalId};message='向 '+body.memberId+' 发放 '+body.amount+' 积分，需另一名管理员复核。'
      } else return
      if (!await api.confirm('确认操作',message)) return
      await api.request(path,'POST',body)
      if (task === 'grant') {this.proposalId='';this.setData({memberId:'',amount:'',reason:''})}
      wx.showToast({title:'操作已提交',icon:'success'})
      await this.load()
    } catch (err) { api.failed(this,err) } finally { this.setData({busy:false}) }
  }
})
