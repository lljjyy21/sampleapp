const api = require('../../lib/api')
const examples = require('../../lib/examples')

Component({
  options: { styleIsolation: 'apply-shared' },
  data: { exampleCount:examples.length, sms:true, phone:'', smsCode:'', challengeId:'', resendSeconds:0, accepted: false, busy: false, policy: null, error: '', deferred: false, needsPhone:false, privileged: false, totp: '' },
  lifetimes: { attached() { this.loadPolicy() }, detached() { clearTimeout(this.smsTimer); this.detached=true } },
  methods: {
    async loadPolicy() {
      this.setData({ accepted: false, policy: null, needsPhone:false, error: '' })
      try {
        const policy = await api.request('/agreement')
        if(policy.published===false) throw new Error('正式协议尚未发布，当前可先看免费完整示例。')
        if (!policy.version || !policy.text || !policy.privacy) throw new Error('协议和隐私政策尚未就绪。')
        getApp().globalData.policy = policy
        this.setData({ policy })
      } catch (err) { this.setData({ error: err.message }) }
    },
    example() { wx.navigateTo({url:'/pages/example/index'}) },
    read(e) { api.policy(e.currentTarget.dataset.kind) },
    change(e) { this.setData({ accepted: e.detail.value.includes('accept') }) },
    admin() { this.setData({ privileged: !this.data.privileged, totp: '' }) },
    otp(e) { this.setData({ totp: e.detail.value }) },
    defer() { this.setData({ deferred: true, accepted: false, needsPhone:false, totp: '', error: '' }) },
    resume() { this.setData({ deferred: false }); this.loadPolicy() },
    mode() {
      if (this.data.busy) return
      this.setData({sms:!this.data.sms,needsPhone:false,error:'',totp:''})
    },
    enterPhone(e) { this.setData({phone:e.detail.value}) },
    enterCode(e) { this.setData({smsCode:e.detail.value}) },
    changePhone() {
      if(this.data.busy) return
      clearTimeout(this.smsTimer)
      this.setData({challengeId:'',smsCode:'',totp:'',resendSeconds:0,error:''})
    },
    cooldown() {
      clearTimeout(this.smsTimer)
      if(this.detached) return
      const seconds=Math.max(0,Math.ceil((this.smsResendAt-Date.now())/1000))
      this.setData({resendSeconds:seconds})
      if(seconds) this.smsTimer=setTimeout(()=>this.cooldown(),1000)
    },
    async sendSms() {
      if (!this.data.accepted || !this.data.policy || this.data.busy || this.data.resendSeconds) return
      const phone=this.data.phone.trim()
      if (!/^1[3-9][0-9]{9}$/.test(phone)) { this.setData({error:'请输入名单中的 11 位中国大陆手机号。'}); return }
      this.setData({busy:true,error:''})
      try {
        const result=await api.request('/auth/phone/send','POST',{phone,accepted:true,agreementVersion:this.data.policy.version})
        if(this.detached) return
        this.smsResendAt=Date.now()+result.resendAfter*1000
        this.setData({challengeId:result.challengeId,smsCode:'',expiresMinutes:Math.ceil(result.expiresIn/60)})
        this.cooldown()
      } catch(err) { this.setData({error:err.message}) }
      finally { if(!this.detached)this.setData({busy:false}) }
    },
    async smsLogin() {
      const {accepted,policy,busy,phone,smsCode,challengeId,privileged,totp}=this.data
      if (!accepted || !policy || busy || !challengeId) return
      if (!/^[0-9]{6}$/.test(smsCode)) { this.setData({error:'请输入短信中的 6 位验证码。'}); return }
      this.setData({busy:true,error:''})
      try {
        const proof=await new Promise((resolve,reject)=>wx.login({success:resolve,fail:()=>reject(Error('暂时无法验证本次微信身份，请重试。'))}))
        if(!proof.code) throw Error('微信登录凭证无效，请重试。')
        const data={phone,code:smsCode,challengeId,accepted:true,agreementVersion:policy.version,wechatCode:proof.code}
        if(privileged)data.totp=totp
        const result=await api.request('/auth/phone/login','POST',data)
        if(!result.token || !result.user)throw Error('未取得会话，请重新登录。')
        if(this.detached)return
        clearTimeout(this.smsTimer)
        getApp().setSession(result.token,result.user)
        this.triggerEvent('signed')
      } catch(err) {
        const fields={error:err.message}
        if(err.status===403 && /口令|验证器/.test(err.message))fields.privileged=true
        this.setData(fields)
      } finally { if(!this.detached)this.setData({busy:false,totp:''}) }
    },
    login() { return this.authenticate() },
    bindPhone(event) {
      if (!this.data.needsPhone || !this.data.accepted) return
      if (!event.detail.code) { this.setData({ error:'需要您授权验证名单内的本人手机号才能首次绑定。' }); return }
      return this.authenticate(event.detail.code)
    },
    async authenticate(phoneCode) {
      if (!this.data.accepted || !this.data.policy || this.data.busy) return
      if (this.data.privileged && !/^\d{6}$/.test(this.data.totp)) { this.setData({error:'请输入验证器当前的 6 位动态验证码。'}); return }
      this.setData({ busy: true, error: '' })
      try {
        const login = await new Promise((resolve, reject) => wx.login({
          success: resolve, fail: () => reject(new Error('微信登录失败，请重试。'))
        }))
        if (!login.code) throw new Error('微信暂未签发登录凭证，请重试。')
        const data = { code: login.code, agreementVersion: this.data.policy.version, accepted: true }
        if (phoneCode) data.phoneCode=phoneCode
        if (this.data.privileged) data.totp = this.data.totp
        const session = await api.request('/auth/wechat', 'POST', data)
        if (!session.token || !session.user) throw new Error('服务端会话无效，请重新开通。')
        getApp().setSession(session.token, session.user)
        this.triggerEvent('signed')
      } catch (err) {
        if (err.status===428 && !phoneCode) { this.setData({needsPhone:true,error:''}); return }
        if (err.status === 409) await this.loadPolicy()
        this.setData({ error: err.message })
      } finally { this.setData({ busy: false, totp: '' }) }
    }
  }
})
