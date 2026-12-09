'use strict';

const phoneLogin = (() => {
  function payload(form) {
    const terms = state.agreement;
    if (!terms?.text || !terms?.privacy || terms.published === false) throw Error('签约文件暂不可用，请稍后重试。');
    const number = form.elements.phone.value.trim().replace(/[\s-]/g, '').replace(/^(\+86|0086)/, '');
    if (!/^1[3-9][0-9]{9}$/.test(number)) {
      form.elements.phone.focus();
      throw Error('请输入协会名单中的 11 位手机号。');
    }
    if (!form.elements.accepted.checked) {
      form.elements.accepted.focus();
      throw Error('请先阅读并勾选会员使用协议和隐私政策。');
    }
    return {phone:number, accepted:true, agreementVersion:terms.version, client:clientKind()};
  }

  function cooldown(form) {
    clearTimeout(form.smsTimer);
    if (!form.isConnected) return;
    const seconds = Math.max(0, Math.ceil(((Number(form.dataset.resendAt)||0) - Date.now()) / 1000));
    const button = form.querySelector('[data-act="sms-resend"]');
    button.disabled = seconds > 0 || form.dataset.busy === 'yes';
    button.textContent = seconds ? seconds+' 秒后重发' : form.dataset.challenge ? '重新获取' : '获取验证码';
    if (seconds) form.smsTimer = setTimeout(() => cooldown(form), 1000);
  }

  function reset(form) {
    if (form.dataset.busy === 'yes') return;
    delete form.dataset.challenge;
    delete form.dataset.resendAt;
    form.elements.code.value = form.elements.totp.value = '';
    form.elements.phone.readOnly = false;
    form.querySelector('[data-act="sms-change"]').hidden = true;
    form.querySelector('.status').textContent = '';
    cooldown(form);
    form.elements.phone.focus();
  }

  async function resend(form) {
    if (form.dataset.busy === 'yes' || Date.now() < Number(form.dataset.resendAt)) return;
    let sent = Boolean(form.dataset.challenge);
    try {
      const data = payload(form);
      form.dataset.busy = 'yes';
      form.elements.phone.readOnly = true;
      cooldown(form);
      const result = await api('/auth/phone/send', {json:data});
      if (!form.isConnected) return;
      sent = true;
      form.dataset.challenge = result.challengeId;
      form.dataset.resendAt = String(Date.now() + result.resendAfter * 1000);
      form.elements.phone.value = data.phone;
      form.elements.code.value = '';
      form.querySelector('[data-act="sms-change"]').hidden = false;
      form.querySelector('.status').textContent = '如该号码已登记，请在 '+Math.ceil(result.expiresIn / 60)+' 分钟内输入收到的短信验证码。';
      form.elements.code.focus();
    } catch (err) {
      showError(err,form);
    } finally {
      delete form.dataset.busy;
      form.elements.phone.readOnly = sent;
      cooldown(form);
    }
  }

  async function submit(form) {
    if (form.dataset.busy === 'yes') return;
    const data = payload(form);
    if (!form.dataset.challenge) {
      form.querySelector('[data-act="sms-resend"]').focus();
      throw Error('请先获取短信验证码。');
    }
    const code = form.elements.code.value.trim();
    if (!/^[0-9]{6}$/.test(code)) {
      form.elements.code.focus();
      throw Error('请输入 6 位短信验证码。');
    }
    form.dataset.busy = 'yes';
    try {
      const result = await api('/auth/phone/login',{json:{...data,challengeId:form.dataset.challenge,code,totp:form.elements.totp.value.trim()}});
      if (!form.isConnected) return;
      clearTimeout(form.smsTimer);
      state.user = result.user;
      notifySessionChange();
      await route();
    } catch (err) {
      if (err.status===403 && /口令|验证器/.test(err.message)) {
        form.querySelector('.admin-factor').open = true;
        form.elements.totp.focus();
      }
      throw err;
    } finally {
      delete form.dataset.busy;
      if (form.isConnected) cooldown(form);
    }
  }
  return {resend,reset,submit};
})();
