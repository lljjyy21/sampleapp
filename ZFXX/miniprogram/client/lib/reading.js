const api = require('./api')
async function open(id, title, qualified) {
  if (!qualified) { wx.showModal({ title: '共享资格待确认', content: '请先提交贡献，由协会审批您的共享资格。', showCancel: false }); return }
  const access=await api.request('/assets/'+encodeURIComponent(id)+'/access')
  if (!access.unlocked && !await api.confirm('在线阅读', '首次解锁此版本扣 2 积分，授权有效期内复阅免费。', '确认阅读')) return
  const result = await api.request('/assets/' + encodeURIComponent(id) + '/unlock', 'POST', { confirmed: true, revision:access.revision })
  const pages = Number(result.pages)
  if (!Number.isInteger(pages) || pages < 1) throw new Error('服务端尚未提供可阅读页图。')
  wx.navigateTo({ url: '/pages/reader/index?id=' + encodeURIComponent(id) + '&pages=' + pages + '&title=' + encodeURIComponent(title || '在线阅读') })
}
module.exports = { open }
