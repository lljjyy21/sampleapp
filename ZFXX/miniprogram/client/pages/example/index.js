const examples = require('../../lib/examples')
Page({
  data:{examples, selected:0, item:examples[0],directoryOpen:true},
  onLoad(options) { this.open(Number(options.index) || 0) },
  toggleDirectory() { this.setData({directoryOpen:!this.data.directoryOpen}) },
  choose(e) {
    this.open(Number(e.currentTarget.dataset.index))
    if(wx.pageScrollTo)wx.pageScrollTo({scrollTop:0,duration:200})
  },
  open(index) {
    if(!examples[index])index=0
    this.setData({selected:index,item:examples[index]})
  }
})
