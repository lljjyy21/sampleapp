const fs=require('node:fs');
const path=require('node:path');
const read=name=>fs.readFileSync(path.join(__dirname,name),'utf8');
const html=read('index.html').replace('/* RULES */',()=>read('rules.js')).replace('/* APP */',()=>read('app.js'));
const output=path.join(__dirname,'..','程序');
fs.mkdirSync(output,{recursive:true});
fs.writeFileSync(path.join(output,'投标助手.html'),html);
