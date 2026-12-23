'use strict';
document.querySelectorAll('.tailor-delete').forEach(form => {
  form.addEventListener('submit', e => { if (!window.confirm('Delete this saved optimization summary?')) e.preventDefault(); });
});
const form = document.getElementById('tailor-form');
if (form) {
  const $ = id => document.getElementById(id);
  const csrf = form.elements.csrf_token.value;
  const signed = form.dataset.signedIn === 'yes';
  let draft = null, busy = false;
  const buttons = ['download-pdf','download-docx','save-summary'].map($).filter(Boolean);
  function setStatus(el, message, error=false) { el.textContent=message; el.classList.toggle('error', error); }
  function escReg(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function regex(k, flags='iu') { return new RegExp('(?<![\\p{L}\\p{N}_+#])'+escReg(k)+'(?![\\p{L}\\p{N}_+#])',flags); }
  function score(values, keys) {
    const text=values.join('\n');
    const matched=keys.filter(k=>regex(k).test(text));
    return {score:keys.length?Math.round(matched.length*100/keys.length):null,matched,missing:keys.filter(k=>!matched.includes(k))};
  }
  function tags(el, items, type) {
    el.replaceChildren();
    if(!items.length){const s=document.createElement('span');s.className='muted';s.textContent='None';el.append(s);}
    items.forEach(k=>{const s=document.createElement('span');s.className='tag '+type;s.textContent=k;el.append(s);});
  }
  function syncButtons() {
    buttons.forEach(b=>{b.disabled=busy||!draft||!$('reviewed').checked||(b.id==='save-summary'&&!draft.saved);});
  }
  function displayScores() {
    if(!draft)return;
    const edits = currentEdits();
    const after=score(draft.units.map(u=>edits[u.id]??u.text),draft.keywords);
    $('original-score').textContent=draft.before.score===null?'—':draft.before.score+'%';
    $('tailored-score').textContent=after.score===null?'—':after.score+'%';
    $('before-bar').style.width=(draft.before.score??0)+'%';
    $('after-bar').style.width=(after.score??0)+'%';
    $('edit-count').textContent=Object.keys(edits).length;
    tags($('added-keywords'),after.matched.filter(k=>!draft.before.matched.includes(k)),'good');
    tags($('present-keywords'),after.matched.filter(k=>draft.before.matched.includes(k)),'good');
    tags($('missing-keywords'),after.missing,'missing');
  }
  function currentEdits() {
    const result={};
    if(!draft)return result;
    for(const u of draft.units){ const input=$('edit-'+u.id); if(input&&input.value!==u.text)result[u.id]=input.value; }
    return result;
  }
  function highlight(el,text,old) {
    el.replaceChildren();
    if(text===old){el.textContent=text;return;}
    const ranges=[];
    for(const k of draft.keywords){
      if(regex(k).test(old))continue;
      for(const match of text.matchAll(regex(k,'giu')))ranges.push([match.index,match.index+match[0].length,'']);
    }
    // If a phrase was tightened rather than a keyword added, mark the changed region.
    if(!ranges.length){
      let start=0,end=0;
      while(start<old.length&&start<text.length&&old[start]===text[start])start++;
      while(end<old.length-start&&end<text.length-start&&old[old.length-1-end]===text[text.length-1-end])end++;
      if(text.length-end>start)ranges.push([start,text.length-end,'changed-words']);
    }
    ranges.sort((a,b)=>a[0]-b[0]||b[1]-a[1]);
    let cursor=0;
    for(const [a,b,css] of ranges){if(a<cursor)continue;el.append(document.createTextNode(text.slice(cursor,a)));const mark=document.createElement('mark');mark.className=css;mark.textContent=text.slice(a,b);el.append(mark);cursor=b;}
    el.append(document.createTextNode(text.slice(cursor)));
  }
  function invalidateReview() {
    $('reviewed').checked=false;
    $('pdf-image').hidden=true;
    if(draft.kind==='pdf')setStatus($('preview-status'),'Edits changed. Render a new page preview if needed.');
    syncButtons();
  }
  function renderBlocks() {
    const list=$('edit-blocks');list.replaceChildren();
    const frag=document.createDocumentFragment();
    for(const u of draft.units) {
      const wrapper=document.createElement('div'); wrapper.className='edit-block';
      const meta=document.createElement('div');meta.className='edit-location';meta.textContent=u.location+(u.editable?'':' · locked');wrapper.append(meta);
      const row=document.createElement('div');row.className='edit-row';
      const original=document.createElement('div');original.className='original-block';original.textContent=u.text;
      const right=document.createElement('div');
      const input=document.createElement('textarea');input.id='edit-'+u.id;input.className='edit-value';input.rows=Math.min(5,Math.max(2,Math.ceil(u.text.length/90)));input.maxLength=Math.max(3000,u.text.length+600);input.value=draft.edits[u.id]??u.text;input.readOnly=!u.editable;input.setAttribute('aria-label','Tailored text block '+u.id+' '+u.location);
      const live=document.createElement('div');live.className='live-block';live.setAttribute('aria-label','Live preview of text block '+u.id);
      const size=Math.max(12,Math.min(28,(Number(u.style.size)||11)*4/3));
      for(const el of [original,live]){el.style.fontSize=size+'px';el.style.fontWeight=u.style.bold?'700':'400';el.style.fontStyle=u.style.italic?'italic':'normal';if(/^#[\da-f]{6}$/i.test(u.style.color))el.style.color=u.style.color;}
      const info=document.createElement('div');info.className='edit-meta';
      const label=document.createElement('span');info.append(label);
      const revert=document.createElement('button');revert.type='button';revert.textContent='Restore original';info.append(revert);
      function update(){highlight(live,input.value,u.text);label.textContent=input.value!==u.text?'Modified':u.editable?'Unchanged':'Formatting-sensitive text';revert.hidden=input.value===u.text||!u.editable;}
      input.addEventListener('input',()=>{input.value=input.value.replace(/[\r\n\t\x00-\x1f]/g,' ');update();displayScores();invalidateReview();});
      revert.addEventListener('click',()=>{input.value=u.text;update();displayScores();invalidateReview();});
      right.append(input,info,live);row.append(original,right);wrapper.append(row);frag.append(wrapper);update();
    }
    list.append(frag);displayScores();
  }
  function draftForm() {
    const data=new FormData();data.append('csrf_token',csrf);data.append('resume',draft.file);
    data.append('token',draft.token);data.append('edits',JSON.stringify(currentEdits()));
    data.append('reviewed',$('reviewed').checked?'yes':'no');data.append('reflow',$('reflow').checked?'yes':'no');return data;
  }
  async function failure(response) {
    try {const data=await response.json();return data.error||data.message||'Request failed. Try again.';} catch {return 'Request failed. Refresh the page and try again.';}
  }
  form.querySelectorAll('[name=kind]').forEach(r=>r.addEventListener('change',()=>{ $('tailor-job').placeholder=r.value==='title'?'e.g. Python developer':'Paste the job description and required skills…'; }));
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy)return;
    const file=$('tailor-file').files[0];if(!file)return;
    if(file.size>5*1024*1024){setStatus($('tailor-status'),'Choose a file under 5 MB.',true);return;}
    const fd=new FormData(form);
    busy=true;$('generate-tailor').disabled=true;syncButtons();setStatus($('tailor-status'),'Generating your draft…');
    try{
      const res=await fetch(form.action,{method:'POST',body:fd,credentials:'same-origin'});
      if(!res.ok)throw new Error(await failure(res));
      const data=await res.json();draft={...data,file};
      $('tailor-results').hidden=false;$('reviewed').checked=false;$('reflow').checked=false;
      $('pdf-preview-panel').hidden=data.kind!=='pdf';$('pdf-image').hidden=true;$('preview-page').value=1;setStatus($('preview-status'),'Select Original page or Edited page.');
      $('result-mode').textContent=(data.mode==='ai'?'AI-assisted':'Rule-based')+' · '+file.name+(data.saved?' · Summary saved':' · Temporary draft');
      $('tailor-warnings').replaceChildren();
      data.warnings.forEach(w=>{const p=document.createElement('p');p.className='tailor-note';p.textContent=w;$('tailor-warnings').append(p);});
      $('export-note').textContent=data.kind==='docx'?'DOCX preserves existing document structure and formatting; layout may naturally reflow when wording changes. PDF conversion is a reformatted copy.':'PDF preserves original page layout only if replacements fit and compatible fonts are available. DOCX conversion reconstructs the text.';
      setStatus($('export-status'),'');renderBlocks();
      setStatus($('tailor-status'),'Draft ready. Review the changes below.');
      $('tailor-results').scrollIntoView({behavior:'smooth',block:'start'});
    }catch(e){setStatus($('tailor-status'),e.message,true);}
    finally{busy=false;$('generate-tailor').disabled=false;syncButtons();}
  });
  $('reviewed').addEventListener('change',syncButtons);
  $('reflow').addEventListener('change',()=>{$('pdf-image').hidden=true;});
  $('reset-draft').addEventListener('click',()=>{if(!draft)return;renderBlocks();invalidateReview();});
  async function download(fmt) {
    if(busy||!draft||!$('reviewed').checked)return;
    busy=true;syncButtons();setStatus($('export-status'),'Preparing '+fmt.toUpperCase()+'…');
    try{
      const res=await fetch(fmt==='pdf'?form.dataset.downloadPdf:form.dataset.downloadDocx,{method:'POST',body:draftForm(),credentials:'same-origin'});
      if(!res.ok)throw new Error(await failure(res));
      const blob=await res.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');
      a.href=url;a.download='resumelens-tailored.'+fmt;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
      const layout=res.headers.get('X-ResumeLens-Layout');
      const history=res.headers.get('X-ResumeLens-History');
      setStatus($('export-status'),(layout==='reformatted'?'Reformatted copy downloaded. Review all pages and layout.':'Original-format export downloaded. Review the final layout.')+(signed?(history==='saved'?' Final summary saved.':' Summary was not saved.'):''));
    }catch(e){setStatus($('export-status'),e.message,true);}
    finally{busy=false;syncButtons();}
  }
  $('download-pdf').addEventListener('click',()=>download('pdf'));$('download-docx').addEventListener('click',()=>download('docx'));
  if($('save-summary'))$('save-summary').addEventListener('click',async()=>{
    if(busy||!draft||!$('reviewed').checked)return;
    busy=true;syncButtons();setStatus($('export-status'),'Saving summary…');
    try{const r=await fetch(form.dataset.save,{method:'POST',body:draftForm(),credentials:'same-origin'});if(!r.ok)throw new Error(await failure(r));setStatus($('export-status'),'Final summary saved to your dashboard.');}
    catch(e){setStatus($('export-status'),e.message,true);}finally{busy=false;syncButtons();}
  });
  async function preview(original){
    if(busy||!draft)return;
    busy=true;syncButtons();$('preview-edited').disabled=true;$('preview-original').disabled=true;
    $('pdf-image').hidden=true;setStatus($('preview-status'),'Rendering PDF page…');
    try{
      const data=draftForm();data.append('page',$('preview-page').value);if(original)data.append('original','yes');
      const response=await fetch(form.dataset.preview,{method:'POST',body:data,credentials:'same-origin'});
      if(!response.ok)throw new Error(await failure(response));
      const r=await response.json();$('pdf-image').src='data:image/png;base64,'+r.image;$('pdf-image').hidden=false;$('preview-page').max=r.pages;
      setStatus($('preview-status'),(original?'Original':r.layout==='reformatted'?'Reformatted preview':'Edited original-layout preview')+' · Page '+r.page+' of '+r.pages);
    }catch(e){setStatus($('preview-status'),e.message,true);}
    finally{busy=false;syncButtons();$('preview-edited').disabled=false;$('preview-original').disabled=false;}
  }
  $('preview-original').addEventListener('click',()=>preview(true));$('preview-edited').addEventListener('click',()=>preview(false));
}
