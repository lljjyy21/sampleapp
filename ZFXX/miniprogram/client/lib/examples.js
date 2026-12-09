const first = require('../pages/example/case')
module.exports = [first].concat(first.more || []).map(({title, question, answer, source}) => ({
  title, question, answer, source, preview:(answer || '').split('\n')[0]
}))
