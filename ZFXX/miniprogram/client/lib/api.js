const config = require('../config')

function endpoint(path) {
  const origin = config.apiOrigin.trim().replace(/\/$/, '')
  const simulator = config.environment === 'development' && /^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(origin)
    && typeof wx !== 'undefined' && wx.getSystemInfoSync && wx.getSystemInfoSync().platform === 'devtools'
  if (!simulator && !/^https:\/\/[a-z0-9.-]+(:\d+)?$/i.test(origin)) {
    throw new Error('服务地址尚未配置。请联系运营方设置小程序 HTTPS 域名。')
  }
  return origin + '/api' + path
}

function response(status, data, token) {
  if (status >= 200 && status < 300) return data
  if (status === 401 && token && getApp().globalData.token === token) getApp().setSession('', null)
  const error = new Error(data && typeof data.error === 'string' ? data.error : '请求失败，请稍后重试。')
  error.status = status
  throw error
}

function request(path, method = 'GET', data, binary = false) {
  return new Promise((resolve, reject) => {
    const token = getApp().globalData.token
    wx.request({
      url: endpoint(path), method, data,
      header: Object.assign({ 'X-ZFXX-Client':'wechat' }, token ? { Authorization: 'Bearer ' + token } : {}),
      responseType: binary ? 'arraybuffer' : 'text', timeout: path === '/ask' ? 90000 : 30000,
      success(result) {
        try { resolve(response(result.statusCode, result.data, token)) } catch (err) { reject(err) }
      },
      fail() { reject(new Error('连接失败，请检查网络后重试。')) }
    })
  })
}

function upload(path, data, route='/assets/upload') {
  return new Promise((resolve, reject) => {
    const token = getApp().globalData.token
    wx.uploadFile({
      url: endpoint(route), filePath: path, name: 'file', formData: data,
      header: { Authorization: 'Bearer ' + token, 'X-ZFXX-Client':'wechat' }, timeout: 90000,
      success(result) {
        try {
          let body = {}
          try { body = JSON.parse(result.data) } catch (_) {}
          resolve(response(result.statusCode, body, token))
        } catch (err) { reject(err) }
      },
      fail() { reject(new Error('上传连接中断，请检查本人贡献记录后重试。')) }
    })
  })
}

function confirm(title, content, label = '确认') {
  return new Promise(resolve => wx.showModal({
    title, content, confirmText: label, confirmColor: '#24523b',
    success: result => resolve(result.confirm), fail: () => resolve(false)
  }))
}

function failed(page, err) {
  page.setData({ error: err.message || '操作失败，请稍后重试。', user: getApp().globalData.user })
}

function policy(kind) { wx.navigateTo({ url: '/pages/policy/index?kind=' + kind }) }
function requestId() { return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2) }

module.exports = { request, upload, confirm, failed, policy, requestId }
