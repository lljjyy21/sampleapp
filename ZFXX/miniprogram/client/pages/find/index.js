const api = require('../../lib/api')
const reading = require('../../lib/reading')
const examples = require('../../lib/examples')
const ANSWER_DISPLAY_MS = 40000

Page({
  data: { user: null, mode: 'ask', pane:'home', query: '', followup:'', recent:[], examples, items: [], answer: '', sources: [], fee: null, reread:false, asking: false, loading: false, error: '', searched: false },
  onShow() { this.visible = true; this.refresh() },
  onHide() { this.visible = false; this.searchSeq = (this.searchSeq || 0) + 1; this.clearAnswer(); this.setData({items:[],recent:[]}) },
  onUnload() { this.onHide() },
  clearAnswer() {
    clearTimeout(this.answerTimer)
    this.answerGeneration=(this.answerGeneration || 0)+1
    const reread=Boolean(this.askKey && this.completed===this.data.query.trim())
    this.setData({answer:'',sources:[],fee:null,reread,asking:false})
  },
  async refresh() {
    const user = getApp().globalData.user
    if (this.owner !== (user && user.id)) {
      this.owner = user && user.id
      this.askKey = ''
      this.completed = ''
      this.clearAnswer()
      this.followContext=''
      this.setData({ query:'', followup:'', pane:'home', mode:'ask', items:[],recent:[] })
    }
    this.setData({ user, error: '' })
    if (!user) return
    try {
      const current = await api.request('/me')
      if (!this.visible) return
      getApp().globalData.user = current
      this.setData({ user: current })
      await this.search()
    } catch (err) { api.failed(this, err) }
  },
  switchMode(e) {
    this.clearAnswer()
    const mode=e.currentTarget.dataset.mode
    this.setData({ mode, pane:'home', error: '' })
    return this.search()
  },
  home() { this.clearAnswer(); this.setData({pane:'home',mode:'ask',followup:'',error:''});return this.search() },
  progress() { wx.navigateTo({url:'/pages/records/index?kind=mine'}) },
  changeFollowup(e) { this.setData({followup:e.detail.value}) },
  async follow() {
    const question=this.data.followup.trim(),previous=this.data.query
    if (!question || this.data.asking || this.confirmingFollow) return
    if(!this.data.user.qualified){this.setData({error:'共享资格获批后可继续提问。'});return}
    if(('前一问：'+previous.slice(0,120)+'。追问：'+question).length>600){
      this.setData({error:'请缩短追问，使本次问题与前问摘要合计不超过 600 字。'});return
    }
    this.confirmingFollow=true
    try {
      if(!await api.confirm('提交追问','有效回答扣 3 积分。没有可用来源或生成失败时不扣分。','确认追问'))return
      if(!this.visible || this.data.pane!=='answer' || previous!==this.data.query)return
      this.askKey='';this.completed='';this.clearAnswer();this.followContext=previous
      this.setData({query:question,followup:'',reread:false})
      return await this.ask(true)
    }finally{this.confirmingFollow=false}
  },
  example(e) {
    const selected=Number(e && e.currentTarget.dataset.index) || 0
    wx.navigateTo({url:'/pages/example/index'+(selected?'?index='+selected:'')})
  },
  points() { wx.navigateTo({url:'/pages/records/index?kind=ledger'}) },
  change(e) {
    const query = e.detail.value
    if (query !== this.data.query) { this.askKey = ''; this.completed=''; this.followContext='';this.clearAnswer(); this.setData({query,reread:false}) }
  },
  submit() { return this.data.mode === 'search' ? this.search() : this.ask() },
  async search() {
    const seq = this.searchSeq = (this.searchSeq || 0) + 1
    const query = this.data.mode === 'search' ? this.data.query.trim() : ''
    if(query.length>200){this.setData({items:[],searched:true,error:'资料关键词请控制在 200 字以内，已保留您的输入。',loading:false});return}
    this.setData({ loading: true, error: '', searched: Boolean(query) })
    try {
      const result = await api.request('/assets?q=' + encodeURIComponent(query))
      if (this.searchSeq === seq) {
        const items=result.items || []
        this.setData({items,...(!query ? {recent:items.slice(0,3)} : {})})
      }
    } catch (err) { if (this.searchSeq === seq) api.failed(this, err) }
    finally { if (this.searchSeq === seq) this.setData({ loading: false }) }
  },
  async ask(confirmedFollow) {
    const question = this.data.query.trim()
    if (!question) { this.setData({error:'请输入想问的问题。'}); return }
    if (this.data.asking) return
    if (!this.data.user.qualified) { this.setData({ error: '请先提交贡献，待协会审批共享资格后即可提问。' }); return }
    if (this.data.answer && this.completed === question) return
    const generation=this.answerGeneration || 0
    const isCurrent=()=>this.visible && (this.answerGeneration || 0)===generation && this.data.mode==='ask' && this.data.query.trim()===question
    const reread=Boolean(this.askKey && this.completed===question)
    this.setData({ asking: true, error: '' })
    try {
      const prompt=this.followContext?'前一问：'+this.followContext.slice(0,120)+'。追问：'+question:question
      if(prompt.length>600)throw Error('请缩短追问，使本次问题与前问摘要合计不超过 600 字。')
      if (!reread && confirmedFollow!==true && !await api.confirm('获取 AI 回答', '有效回答扣 3 积分。没有可用来源或生成失败时不扣分。', '确认提问')) return
      if (!isCurrent()) return
      const requestId = this.askKey || api.requestId()
      this.askKey = requestId
      const result = await api.request('/ask', 'POST', { question:prompt, confirmed: true, requestId })
      if (isCurrent()) {
        this.completed = question
        const sources=(result.sources || []).map((source,index)=>({...source,key:source.id+'-'+index}))
        this.setData({ pane:'answer', answer: result.answer || '暂无可用资料。', sources, fee: reread ? 0 : result.charged, reread:false })
        clearTimeout(this.answerTimer)
        this.answerTimer=setTimeout(()=>{if(isCurrent()) this.clearAnswer()},ANSWER_DISPLAY_MS)
        const current = await api.request('/me')
        if (!isCurrent()) return
        getApp().globalData.user = current
        this.setData({ user: current })
      }
    } catch (err) { if(isCurrent()) {this.clearAnswer();api.failed(this, err)} }
    finally { if(isCurrent()) this.setData({ asking: false }) }
  },
  async read(e) {
    if (this.opening) return
    this.opening = true
    try { if (!this.data.user.qualified) { this.home(); this.setData({error:'完整阅读需要共享资格。可先看免费示例，或提交贡献后查看审批进度。'});return }
      await reading.open(e.currentTarget.dataset.id, e.currentTarget.dataset.title, this.data.user.qualified) }
    catch (err) { api.failed(this, err) } finally { this.opening = false }
  },
  async contact(e) {
    try {
      const result = await api.request('/assets/' + encodeURIComponent(e.currentTarget.dataset.id) + '/contact')
      wx.showModal({ title:'授权对接人', content: result.contact || '尚未登记联系方式', showCancel:false })
    } catch (err) { api.failed(this, err) }
  },
  async favorite(e) {
    try {
      await api.request('/assets/'+encodeURIComponent(e.currentTarget.dataset.id)+'/favorite','POST',{saved:true})
      wx.showToast({title:'已加入我的收藏',icon:'success'})
    } catch(err) {api.failed(this,err)}
  },
  async rating(e) {
    try {
      const r=await api.request('/ratings?assetId='+encodeURIComponent(e.currentTarget.dataset.id))
      const scope=r.product+' · '+r.version+'\n'+r.scenario+' · '+r.period+'\n'
      const stats=r.mean==null ? '企业样本不足 3 家，暂不展示综合评分。' : '平均 '+r.mean+' 星，再选意愿 '+r.wouldChoosePercent+'%。'
      wx.showModal({ title:'免费评价汇总',content:scope+'已授权独立企业 '+r.sampleCount+' 家。'+stats,showCancel:false })
    } catch(err) {api.failed(this,err)}
  },
  goShare() { wx.switchTab({ url: '/pages/share/index' }) }
})
