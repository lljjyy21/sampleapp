const api = require('../../lib/api')
const kinds = ['资料', '经验', '评价', '技术', '专利']
const choices=[
  {type:'资料',title:'登记资料',note:'清单、模板、报告与工具',reward:10,icon:'file-text'},
  {type:'经验',title:'分享经验',note:'做法、过程与复盘',reward:10,icon:'message-square'},
  {type:'评价',title:'写评价',note:'实际使用的产品或服务',reward:5,icon:'badge-check'},
  {type:'技术',title:'登记技术',note:'技术说明与授权对接',reward:30,icon:'layers'},
  {type:'专利',title:'登记专利',note:'权属证明与许可意向',reward:30,icon:'clipboard-list'}
]
const empty = () => ({ title:'', summary:'', content:'', source:'', rightsHolder:'', contact:'', representativeId:'', designated:'', memberIds:'' })
const ids = value => value.split(/[,，、\s]+/).map(s => s.trim()).filter(Boolean)
const blankRating=()=>({product:'',version:'',scenario:'',period:'',score:0,wouldChoose:null})
const blank=()=>({ownership:'own',originalEnterprise:false,suggestedTitle:'',notesOpen:false,scopeOpen:false,form:empty(),rating:blankRating(),type:kinds[0],file:null,attachmentName:'',originalFilename:'',originalExpiry:'',originalText:'',showOriginal:false,expiryDate:'',consent:false,selected:false,enterprise:false,editId:'',revision:0,reviewReason:'',error:'',receipt:''})

Page({
  data: { ...blank(), user:null, choices, ownershipChoices:[{key:'own',label:'本人原创'},{key:'licensed',label:'获授权转载'},{key:'enterprise',label:'企业成果'}], type:'资料', form:empty(), rating:blankRating(), stars:[1,2,3,4,5], file:null, enterprise:false, selected:false, consent:false, busy:false, error:'', receipt:'' },
  onShow() {
    this.refresh()
    const app=getApp().globalData
    const request=app.editSubmission
    if (request) {
      delete app.editSubmission
      if (request.owner===this.owner) this.openRevision(request.id)
    }
  },
  refresh() {
    const user = getApp().globalData.user
    if (this.owner !== (user && user.id)) {
      this.owner = user && user.id
      this.setData(blank())
      if (this.owner) this.restore('')
    }
    this.setData({ user })
  },
  draftKey(id) { return 'zfxx.share.'+encodeURIComponent(this.owner)+'.'+(id || 'new') },
  restore(id,revision) {
    if (!wx.getStorageSync) return
    try {
      const d=wx.getStorageSync(this.draftKey(id))
      if (d && d.form && (!id || d.revision===revision)) {
        const ownership=this.data.originalEnterprise||d.enterprise?'enterprise':d.ownership||((d.form.source||d.form.rightsHolder)?'licensed':'own')
        this.setData({form:d.form,rating:d.rating||blankRating(),type:d.type,selected:d.selected,enterprise:ownership==='enterprise',ownership,suggestedTitle:d.suggestedTitle||'',attachmentName:d.attachmentName || '',expiryDate:d.expiryDate || '',file:null,consent:false})
      }
    } catch (_) { this.setData({error:'暂时无法读取本机草稿。'}) }
  },
  persist() {
    if (!this.owner || !wx.setStorageSync) return
    const {form,rating,type,enterprise,selected,file,attachmentName,revision,editId,expiryDate}=this.data
    try { wx.setStorageSync(this.draftKey(editId),{form,rating,type,enterprise,selected,ownership:this.data.ownership,suggestedTitle:this.data.suggestedTitle||'',attachmentName:file ? file.name : (attachmentName || ''),expiryDate,revision}) }
    catch (_) { this.setData({error:'本机存储不足，草稿尚未保存，请先复制重要文字。'}) }
  },
  updateDraft(values) { this.setData({...values,consent:false,receipt:''});this.persist() },
  async openRevision(id) {
    const owner=this.owner, seq=this.editLoad=(this.editLoad || 0)+1
    this.setData({busy:true,error:''})
    try {
      const a=await api.request('/assets/'+encodeURIComponent(id)+'/edit')
      if (owner!==this.owner || seq!==this.editLoad) return
      const form={...empty(),title:a.title,summary:a.summary,content:a.content || '',source:a.source,rightsHolder:a.rightsHolder,contact:a.contact || '',representativeId:a.representativeId || '',designated:(a.designatedIds || []).join('，'),memberIds:(a.memberIds || []).join('，')}
      this.setData({...blank(),form,rating:a.rating || blankRating(),type:a.type,enterprise:!!a.enterprise,originalEnterprise:!!a.enterprise,ownership:a.enterprise?'enterprise':(a.source && a.source!=='本人原创')||(a.rightsHolder && a.rightsHolder!==this.data.user.name)?'licensed':'own',selected:a.audience==='selected',editId:id,revision:a.revision,reviewReason:a.reviewReason || '',originalFilename:a.filename || '',
        originalText:a.attachmentText || '',originalExpiry:a.expiresAt ? new Date((a.expiresAt+8*3600)*1000).toISOString().slice(0,10) : ''})
      this.restore(id,a.revision)
    } catch(err) { if(owner===this.owner) api.failed(this,err) }
    finally { if(seq===this.editLoad) this.setData({busy:false}) }
  },
  newSubmission() { this.setData(blank());this.restore('') },
  toggleOriginal() { this.setData({showOriginal:!this.data.showOriginal}) },
  expiry(e) { this.updateDraft({expiryDate:e.detail.value}) },
  async discard() {
    const {editId}=this.data
    if (this.data.busy || !await api.confirm('清除本机草稿','确定清除这一份尚未提交的修改？服务器上已有的投稿会保留。','清除')) return
    wx.removeStorageSync(this.draftKey(editId))
    if(editId) await this.openRevision(editId)
    else this.newSubmission()
  },
  edit(e) { this.updateDraft({ ['form.' + e.currentTarget.dataset.key]: e.detail.value }) },
  editRating(e) {
    const key=e.currentTarget.dataset.key
    let value=e.detail.value
    if(key==='product'&&!this.data.file&&!this.data.attachmentName&&(!this.data.form.title||this.data.form.title===this.data.suggestedTitle)){
      const title=value.trim()?value.trim()+'使用评价':''
      this.updateDraft({'rating.product':value,'form.title':title,suggestedTitle:title});return
    }
    if(key==='wouldChoose') value=value==='yes'
    this.updateDraft({['rating.'+key]:value})
  },
  chooseScore(e) {
    const score=Number(e.currentTarget.dataset.score)
    if(Number.isInteger(score)&&score>=1&&score<=5)this.updateDraft({'rating.score':score})
  },
  chooseOwner(e) {
    const ownership=e.currentTarget.dataset.key
    if(!['own','licensed','enterprise'].includes(ownership)||(this.data.originalEnterprise&&ownership!=='enterprise'))return
    this.updateDraft({ownership,enterprise:ownership==='enterprise'})
  },
  toggleNotes(){this.setData({notesOpen:!this.data.notesOpen})},
  toggleScope(){this.setData({scopeOpen:!this.data.scopeOpen})},
  pickKind(e) {
    const type=e.currentTarget.dataset.type
    if(this.data.busy || !kinds.includes(type))return
    if(this.data.type!==type)this.updateDraft({type})

  },
  enterprise(e) { this.updateDraft({ enterprise:e.detail.value }) },
  selected(e) { this.updateDraft({ selected:e.detail.value }) },
  tick(e) { this.setData({ consent:e.detail.value.includes('yes') }) },
  pickFile() {
    wx.chooseMessageFile({ count:1, type:'all',
      success:r => { const f=r.tempFiles[0]; if (f) this.accept(f.path,f.name,f.size) }, fail: err => this.pickError(err) })
  },
  pickImage() {
    wx.chooseMedia({ count:1, mediaType:['image'], sizeType:['compressed'], sourceType:['album','camera'],
      success:r => {
        const f=r.tempFiles[0];if(!f)return
        const path=f.tempFilePath, name=path.split('/').pop().split('?')[0]
        if(/\.(png|jpe?g|webp)$/i.test(name)){this.accept(path,name,f.size);return}
        wx.getImageInfo({src:path, success:info=>{
          const ext=String(info.type||'').toLowerCase()
          if(['png','jpg','jpeg','webp'].includes(ext))this.accept(path,'选取图片.'+ext,f.size)
          else this.setData({error:'该图片格式暂不支持，请导出为 JPG、PNG 或 WebP。'})
        },fail:err=>this.pickError(err)})
      }, fail:err => this.pickError(err) })
  },
  pickError(err) { if (!(err.errMsg || '').includes('cancel')) this.setData({ error:'无法选取文件，请检查微信隐私授权后重试。' }) },
  accept(path,name,size) {
    if (size===0) { this.setData({ error:'文件为空（0 字节），请重新选择。' }); return }
    if (size > 10 * 1024 * 1024) { this.setData({ error:'单份文件最多 10 MiB。' }); return }
    if (/\.(xlsx?|pptx?)$/i.test(name)) { this.setData({error:'暂不支持 Excel 或 PowerPoint 附件，请导出为 PDF 后提交。'}); return }
    if (!/\.(pdf|docx?|png|jpe?g|webp)$/i.test(name)) { this.setData({ error:'请选择 PDF、Word、PNG、JPEG 或 WebP。' }); return }
    const update={file:{path,name,size},attachmentName:name,error:''}
    if(!this.data.form.title.trim()||this.data.form.title===this.data.suggestedTitle){
      const title=name.replace(/\.[^.]+$/,'').slice(0,120)
      update['form.title']=update.suggestedTitle=title
    }
    this.updateDraft(update)
  },
  remove() {
    const update={file:null,attachmentName:''}
    if(this.data.form.title===this.data.suggestedTitle)update['form.title']=update.suggestedTitle=''
    this.updateDraft(update)
  },
  async submit() {
    if (this.data.busy) return
    const owner=this.owner
    const {form:f, type, consent, file, enterprise, selected} = this.data
    try {
      if (this.data.attachmentName && !file) throw new Error('请重新选择草稿中的附件，或移除附件记录后继续。')
      if (!consent||!f.title.trim())throw new Error('请填写标题并确认本次授权。')
      const personal=!enterprise && this.data.ownership==='own'
      if(!personal && (!f.source.trim()||!f.rightsHolder.trim()))throw new Error('请填写内容来源和权利主体。')
      if(type!=='评价'&&!file&&!this.data.originalFilename&&!f.content.trim())throw new Error('请填写正文或选择文件。')
      const designatedIds = ids(f.designated)
      const memberIds = ids(f.memberIds)
      if (enterprise && (!f.representativeId.trim() || !designatedIds.length)) throw new Error('请填写企业授权代表及本项成果指定委员的会员编号。')
      if (selected && !memberIds.length) throw new Error('请填写本项成果的授权会员编号。')
      if ((type === '技术' || type === '专利') && !f.contact.trim()) throw new Error('请填写获授权对接人的联系方式。')
      const payload = { type, title:f.title.trim(), summary:f.summary.trim()||f.title.trim(),content:f.content.trim(),consent,source:personal?'本人原创':f.source.trim(),
        rightsHolder:personal?this.data.user.name||'':f.rightsHolder.trim(), contact:f.contact.trim(), enterprise, audience:selected ? 'selected' : 'members', memberIds:selected ? memberIds : [],
        representativeId:enterprise ? f.representativeId.trim() : '', designatedIds:enterprise ? designatedIds : [] }
      if(type==='评价'){
        const r=this.data.rating
        if(!r.product.trim() || !r.version.trim() || !r.scenario.trim() || !r.period || !r.score || r.wouldChoose===null) throw new Error('请补全实际使用评价。')
        payload.rating=r
        if(!payload.content&&!file&&!this.data.originalFilename)payload.content=[r.product+' · '+r.version,r.scenario,r.period+' · '+r.score+' 星',r.wouldChoose?'愿意再次选择':'不愿再次选择'].join('\n')
      }
      this.setData({ busy:true, error:'', receipt:'' })
      const editId=this.data.editId
      if(this.data.expiryDate) payload.expiresAt=Math.floor(Date.parse(this.data.expiryDate+'T23:59:59+08:00')/1000)
      if (editId) {
        payload.revision=this.data.revision
        const path='/assets/'+encodeURIComponent(editId)+'/resubmit'
        if(file) await api.upload(file.path,{metadata:JSON.stringify(payload),filename:file.name},path+'/upload')
        else await api.request(path,'POST',payload)
      } else if (file) {
        const data = {}
        Object.keys(payload).forEach(k => { data[k] = typeof payload[k] === 'object' ? JSON.stringify(payload[k]) : String(payload[k]) })
        data.filename = file.name
        await api.upload(file.path,data)
      } else { await api.request('/assets','POST',payload) }
      if (owner!==this.owner || (owner && owner!==(getApp().globalData.user || {}).id)) return
      if (wx.removeStorageSync && this.owner) wx.removeStorageSync(this.draftKey(editId))
      this.newSubmission()
      this.setData({receipt:enterprise ? '已提交，等待企业授权代表确认。' : '已提交，等待内容审核。内容发布后，协会另行确认个人共享资格。'})
    } catch (err) { api.failed(this, err) } finally { this.setData({ busy:false }) }
  },
  records() { wx.navigateTo({ url:'/pages/records/index?kind=mine' }) }
})
