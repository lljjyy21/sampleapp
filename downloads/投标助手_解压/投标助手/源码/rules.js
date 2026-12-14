// 每个项目保存正在编制的清单、当前稿件和已经发生的操作记录。
function newProject(title) {
  return {schema:1, title, revision:1, items:[], reviewers:[], checked:false,
    draft:null, sealed:null, released:false, receipts:[], history:[]};
}

function record(project, action) {
  project.history.push({time:new Date().toISOString(), action, revision:project.revision});
}

// 改动内容或更换稿件后，旧的确认记录保留在历史，当前稿须重新核验。
function revise(project, reason) {
  project.revision++;
  project.checked=false;
  project.reviewers=[];
  project.sealed=null;
  project.released=false;
  project.receipts=[];
  project.draft=null;
  record(project, reason);
}

function printBlockers(project) {
  const reasons=[];
  if (!project.items.length) reasons.push('交付清单为空');
  for (const item of project.items) {
    if (!item.evidence) reasons.push(item.title+'尚未收件');
  }
  if (!project.draft) reasons.push('尚未登记合卷 PDF');
  if (!project.checked) reasons.push('当前稿尚未完成人工检查');
  if (new Set(project.reviewers).size<2) reasons.push('当前稿需要两位不同复核人');
  return reasons;
}

function submissionBlockers(project) {
  const reasons=printBlockers(project);
  if (!project.sealed) reasons.push('尚未登记核验后的签毕件');
  if (!project.released) reasons.push('尚未记录授权放行');
  for (const channel of new Set(project.items.map(i=>i.channel))) {
    if (!project.receipts.some(r=>r.channel===channel)) reasons.push('缺少'+channel+'回执');
  }
  return reasons;
}

if (typeof module!=='undefined') module.exports={newProject,revise,printBlockers,submissionBlockers};
