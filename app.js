'use strict';
const $=id=>document.getElementById(id);
const state={Q:null,C:null,hits:[],audit:[],objectUrls:[],speechRegions:{Q:[],C:[]},wordIntervals:[],formantResults:[]};
const now=()=>new Date().toISOString();
function log(action,details={}){state.audit.push({time:now(),action,details});}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function fmtDuration(sec){if(!Number.isFinite(sec))return 'Unavailable';let h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),s=(sec%60).toFixed(3).padStart(6,'0');return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${s}`;}
function download(blob,name){const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);}
function caseInfo(){return {caseNumber:$('caseId').value,examiner:$('examiner').value,examinationDate:$('examDate').value||new Date().toISOString().slice(0,10)};}
async function sha256(file){if(!crypto.subtle)throw Error('Web Crypto unavailable. Open this app from HTTPS or localhost.');const buf=await file.arrayBuffer();const hash=await crypto.subtle.digest('SHA-256',buf);return [...new Uint8Array(hash)].map(x=>x.toString(16).padStart(2,'0')).join('');}
async function audioMeta(file){const ctx=new (window.AudioContext||window.webkitAudioContext)();try{const buf=await file.arrayBuffer();const decoded=await ctx.decodeAudioData(buf.slice(0));return {duration:decoded.duration,sampleRate:decoded.sampleRate,channels:decoded.numberOfChannels,decodedFrames:decoded.length,decodedFormat:'Float32 decoded by browser'};}finally{await ctx.close();}}
function drawWave(canvas,buffer){const ctx=canvas.getContext('2d');const w=canvas.width=canvas.clientWidth*devicePixelRatio,h=canvas.height=86*devicePixelRatio;ctx.clearRect(0,0,w,h);ctx.strokeStyle='#61b9f2';ctx.lineWidth=1*devicePixelRatio;const data=buffer.getChannelData(0),step=Math.max(1,Math.floor(data.length/w));ctx.beginPath();for(let x=0;x<w;x++){let min=1,max=-1;for(let j=0;j<step&&x*step+j<data.length;j++){const v=data[x*step+j];min=Math.min(min,v);max=Math.max(max,v);}ctx.moveTo(x,(1+min)*h/2);ctx.lineTo(x,(1+max)*h/2);}ctx.stroke();}
async function loadEvidence(side,file){if(!file)return;const info=$(side.toLowerCase()+'Info');info.textContent='Calculating hash and decoding metadata…';try{const hash=await sha256(file);let meta={};try{meta=await audioMeta(file);}catch(e){meta.decodeError=e.message;}const url=URL.createObjectURL(file);state.objectUrls.push(url);state[side]={file,name:file.name,size:file.size,type:file.type||'Unknown',sha256:hash,meta,url};$(side.toLowerCase()+'Player').src=url;if(meta.duration){const ctx=new (window.AudioContext||window.webkitAudioContext)();const ab=await file.arrayBuffer();const b=await ctx.decodeAudioData(ab.slice(0));state[side].audioBuffer=b;drawWave($(side.toLowerCase()+'Wave'),b);await ctx.close();}
info.innerHTML=`<b>${escapeHtml(file.name)}</b><br>Size: ${file.size.toLocaleString()} bytes<br>Duration: ${fmtDuration(meta.duration)}<br>Decoded sample rate: ${meta.sampleRate||'Unavailable'} Hz<br>Channels: ${meta.channels||'Unavailable'}<br>Original bit depth: Not reliably exposed by browser<br>SHA-256: <code>${hash}</code>`;
log('Evidence imported and hashed',{side,name:file.name,size:file.size,sha256:hash,metadata:meta});$('hashStatus').textContent='Q: '+(state.Q?.sha256||'not selected')+' | C: '+(state.C?.sha256||'not selected');
}catch(e){info.textContent='Import/analysis error: '+e.message;log('Evidence import failed',{side,error:e.message});}}
$('qFile').addEventListener('change',e=>loadEvidence('Q',e.target.files[0]));$('cFile').addEventListener('change',e=>loadEvidence('C',e.target.files[0]));
function norm(s){return s.normalize('NFC').replace(/[\u200B-\u200D\uFEFF]/g,'').trim().toLocaleLowerCase();}
function distance(a,b){const prev=Array.from({length:b.length+1},(_,i)=>i);for(let i=0;i<a.length;i++){let diag=prev[0];prev[0]=i+1;for(let j=0;j<b.length;j++){const old=prev[j+1];prev[j+1]=Math.min(prev[j+1]+1,prev[j]+1,diag+(a[i]===b[j]?0:1));diag=old;}}return prev[b.length];}
function score(a,b){if(a===b)return 100;const max=Math.max([...a].length,[...b].length);if(!max)return 0;return Math.max(0,Math.round(100*(max-distance([...a],[...b]))/max));}
function search(){const clue=norm($('clueInput').value);if(!clue){$('hits').innerHTML='<p class="muted">Enter a clue word or phrase first.</p>';return;}const out=[];for(const side of ['Q','C']){const text=$(side.toLowerCase()+'Transcript').value;const tokens=text.split(/[\s,;.!?।:()[\]{}"“”]+/u).filter(Boolean);for(const token of tokens){const s=score(clue,norm(token));if(s>=55)out.push({side,token,score:s,exact:norm(token)===clue});}}
out.sort((a,b)=>b.score-a.score);state.hits=out;log('Manual transcript clue search',{clue: $('clueInput').value,candidateCount:out.length,method:'Unicode-normalized character edit distance'});$('hits').innerHTML=out.length?out.map((h,i)=>`<div class="hit"><strong>${h.side} candidate ${i+1}: ${escapeHtml(h.token)}</strong><div class="score">${h.exact?'Exact written match':'Approximate written match'} · ${h.score}% text similarity</div><small class="muted">Transcript text only · no audio interval available</small></div>`).join(''):'<p class="muted">No transcript token met the 55% text screening threshold.</p>';}
$('searchClue').addEventListener('click',search);$('clearHits').addEventListener('click',()=>{state.hits=[];$('hits').innerHTML='<p class="muted">Results cleared.</p>';});

// ---------------- Offline voice spectrographic module ----------------
// Energy-based VAD finds speech-like regions, NOT individual words.
// Word intervals are examiner-entered/verified. LPC formants are estimates.
function monoSamples(buffer){
  const n=buffer.length, ch=buffer.numberOfChannels, out=new Float32Array(n);
  for(let c=0;c<ch;c++){const d=buffer.getChannelData(c);for(let i=0;i<n;i++)out[i]+=d[i]/ch;}
  return out;
}
function detectSpeechRegions(side){
  const ev=state[side]; if(!ev?.audioBuffer){alert('Load the '+side+' recording first.');return;}
  const b=ev.audioBuffer, x=monoSamples(b), sr=b.sampleRate;
  const frame=Math.max(1,Math.round(sr*0.025)), hop=Math.max(1,Math.round(sr*0.010));
  const rms=[];
  for(let p=0;p+frame<=x.length;p+=hop){let sum=0;for(let i=0;i<frame;i++)sum+=x[p+i]*x[p+i];rms.push({t:p/sr,r:Math.sqrt(sum/frame)});}
  if(!rms.length){alert('Audio is too short for speech-region detection.');return;}
  const sorted=rms.map(v=>v.r).sort((a,b)=>a-b);
  const noise=sorted[Math.floor((sorted.length-1)*0.20)]||0;
  const peak=sorted[Math.floor((sorted.length-1)*0.90)]||0;
  const threshold=Math.max(noise*2.8,peak*0.075,0.003);
  let active=false,start=0,lastActive=0,regions=[];
  for(const f of rms){
    if(f.r>=threshold){if(!active){active=true;start=f.t;}lastActive=f.t;}
    else if(active && f.t-lastActive>0.22){const end=lastActive+0.025;if(end-start>=0.12)regions.push({start:Math.max(0,start-0.04),end:Math.min(b.duration,end+0.04)});active=false;}
  }
  if(active){const end=lastActive+0.025;if(end-start>=0.12)regions.push({start:Math.max(0,start-0.04),end:Math.min(b.duration,end+0.04)});}
  // Merge adjacent regions separated by less than 180 ms.
  const merged=[];for(const r of regions){const prev=merged[merged.length-1];if(prev&&r.start-prev.end<0.18)prev.end=r.end;else merged.push({...r});}
  state.speechRegions[side]=merged;
  log('Speech regions detected',{side,method:'Short-time RMS energy VAD',threshold,regionCount:merged.length,regions:merged});
  renderSpeechRegions(side);
}
function renderSpeechRegions(side){
  const host=$(side.toLowerCase()+'SpeechRegions'), regs=state.speechRegions[side];
  if(!regs.length){host.innerHTML='<p class="muted">No speech-like regions detected. Adjust expectations for quiet speech/noise; inspect audio manually.</p>';return;}
  host.innerHTML=regs.map((r,i)=>`<div class="speech-region"><span><strong>${side} region ${i+1}</strong><br><small>${fmtDuration(r.start)} – ${fmtDuration(r.end)} (${(r.end-r.start).toFixed(2)} s)</small></span><button class="small-action secondary" data-region-side="${side}" data-region-index="${i}">Use as word interval</button></div>`).join('');
  host.querySelectorAll('[data-region-index]').forEach(btn=>btn.addEventListener('click',()=>{
    const r=regs[Number(btn.dataset.regionIndex)];$('wordSide').value=side;$('wordStart').value=r.start.toFixed(2);$('wordEnd').value=r.end.toFixed(2);$('wordText').focus();
  }));
}
$('detectQ').addEventListener('click',()=>detectSpeechRegions('Q'));
$('detectC').addEventListener('click',()=>detectSpeechRegions('C'));
$('addWordInterval').addEventListener('click',()=>{
  const side=$('wordSide').value,word=$('wordText').value.trim(),start=Number($('wordStart').value),end=Number($('wordEnd').value);
  const dur=state[side]?.meta?.duration;
  if(!state[side]?.audioBuffer){alert('Load the '+side+' recording first.');return;}
  if(!word||!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start||end>dur){alert('Enter a word and valid start/end times within the recording duration.');return;}
  const item={id:crypto.randomUUID?crypto.randomUUID():String(Date.now()+Math.random()),side,word,start,end,formants:null};
  state.wordIntervals.push(item);log('Word interval added',{side,word,start,end,source:'Examiner-entered interval'});renderWordIntervals();$('wordText').value='';$('wordStart').value='';$('wordEnd').value='';
});
function renderWordIntervals(){
  const host=$('wordIntervalList');
  if(!state.wordIntervals.length){host.innerHTML='<p class="muted">No word intervals added.</p>';return;}
  host.innerHTML=state.wordIntervals.map((w,i)=>`<div class="word-row"><strong>${w.side} · ${escapeHtml(w.word)}</strong><br><small>${fmtDuration(w.start)} – ${fmtDuration(w.end)} (${(w.end-w.start).toFixed(2)} s)</small><canvas class="word-spectrogram" id="specCanvas_${i}" height=130></canvas>${w.formants?`<div class="metric-grid">${['F1','F2','F3'].map(k=>`<div class="metric">${k}<b>${w.formants[k]!=null?Math.round(w.formants[k])+' Hz':'Not estimated'}</b></div>`).join('')}</div>`:'<p class="muted">Formants not calculated yet.</p>'}<button class="small-action secondary" data-remove-word="${i}">Remove interval</button></div>`).join('');
  state.wordIntervals.forEach((w,i)=>{const canvas=$('specCanvas_'+i);if(canvas)drawWordSpectrogram(canvas,w);});
  host.querySelectorAll('[data-remove-word]').forEach(b=>b.addEventListener('click',()=>{const w=state.wordIntervals.splice(Number(b.dataset.removeWord),1)[0];log('Word interval removed',{side:w.side,word:w.word,start:w.start,end:w.end});renderWordIntervals();}));
}
// Levinson-Durbin LPC, then locate broad spectral-envelope peaks in plausible formant bands.
function lpcCoefficients(frame,order){
  const n=frame.length, r=new Float64Array(order+1);
  for(let lag=0;lag<=order;lag++){let s=0;for(let i=lag;i<n;i++)s+=frame[i]*frame[i-lag];r[lag]=s;}
  if(r[0]<1e-10)return null;
  let a=new Float64Array(order+1);a[0]=1;let err=r[0];
  for(let i=1;i<=order;i++){
    let acc=r[i];for(let j=1;j<i;j++)acc+=a[j]*r[i-j];
    const k=-acc/(err||1e-12), next=a.slice();next[i]=k;
    for(let j=1;j<i;j++)next[j]=a[j]+k*a[i-j];
    a=next;err*=1-k*k;if(err<=1e-12)break;
  }
  return a;
}
function estimateFrameFormants(samples,sr){
  const pre=new Float64Array(samples.length);for(let i=0;i<samples.length;i++)pre[i]=samples[i]-(i?samples[i-1]*0.97:0);
  for(let i=0;i<pre.length;i++)pre[i]*=0.54-0.46*Math.cos(2*Math.PI*i/(pre.length-1));
  const order=sr>=22050?16:14,a=lpcCoefficients(pre,order);if(!a)return null;
  const nfft=2048,mag=new Float64Array(nfft/2);
  for(let k=1;k<mag.length;k++){const w=2*Math.PI*k/nfft;let re=1,im=0;for(let j=1;j<a.length;j++){re+=a[j]*Math.cos(w*j);im-=a[j]*Math.sin(w*j);}mag[k]=1/Math.max(1e-9,Math.hypot(re,im));}
  const peaks=[];
  for(let k=2;k<mag.length-2;k++){
    if(mag[k]>mag[k-1]&&mag[k]>=mag[k+1]){
      const f=k*sr/nfft;if(f>=150&&f<=4500)peaks.push({f,amp:mag[k]});
    }
  }
  peaks.sort((x,y)=>y.amp-x.amp);
  const chosen=[];
  for(const band of [[180,1000],[650,3000],[1500,4200]]){
    const p=peaks.filter(v=>v.f>=band[0]&&v.f<=band[1]&&chosen.every(c=>Math.abs(c.f-v.f)>180)).sort((x,y)=>y.amp-x.amp)[0];
    if(p)chosen.push(p);
  }
  chosen.sort((x,y)=>x.f-y.f);
  return chosen.length===3?{F1:chosen[0].f,F2:chosen[1].f,F3:chosen[2].f}:null;
}
function drawWordSpectrogram(canvas,w){
  const ev=state[w.side];if(!ev?.audioBuffer)return;const b=ev.audioBuffer,sr=b.sampleRate,x=monoSamples(b);
  const from=Math.max(0,Math.floor(w.start*sr)),to=Math.min(x.length,Math.floor(w.end*sr));
  const frameLen=Math.min(512,Math.max(256,Math.round(sr*0.025))),hop=Math.max(1,Math.round(sr*0.010));
  const frames=[];for(let p=from;p+frameLen<=to;p+=hop){const bins=128,vals=new Float32Array(bins);for(let k=0;k<bins;k++){let re=0,im=0;for(let n=0;n<frameLen;n++){const v=x[p+n]*(0.5-0.5*Math.cos(2*Math.PI*n/(frameLen-1)));const a=2*Math.PI*k*n/frameLen;re+=v*Math.cos(a);im-=v*Math.sin(a);}vals[k]=20*Math.log10(Math.max(1e-7,Math.hypot(re,im)));}frames.push(vals);}
  const dpr=window.devicePixelRatio||1,ww=Math.max(320,canvas.clientWidth||320),hh=130;canvas.width=ww*dpr;canvas.height=hh*dpr;const ctx=canvas.getContext('2d');ctx.fillStyle='#07111f';ctx.fillRect(0,0,canvas.width,canvas.height);
  if(!frames.length){ctx.fillStyle='#9aabc0';ctx.font=`${12*dpr}px sans-serif`;ctx.fillText('Insufficient interval for spectrogram',8*dpr,22*dpr);return;}
  let min=Infinity,max=-Infinity;for(const fr of frames)for(const v of fr){min=Math.min(min,v);max=Math.max(max,v);}const rows=frames[0].length,cellW=canvas.width/frames.length,cellH=canvas.height/rows;
  for(let i=0;i<frames.length;i++)for(let k=0;k<rows;k++){const z=Math.max(0,Math.min(1,(frames[i][k]-min)/(max-min||1)));const g=Math.round(20+z*225);ctx.fillStyle=`rgb(${Math.round(g*.55)},${Math.round(g*.8)},${g})`;ctx.fillRect(i*cellW,canvas.height-(k+1)*cellH,Math.ceil(cellW),Math.ceil(cellH)+1);}
  ctx.fillStyle='#fff';ctx.font=`${10*dpr}px sans-serif`;ctx.fillText('0–'+Math.round(sr/2)+' Hz · relative magnitude',6*dpr,12*dpr);
}
function calculateWordFormants(side,start,end){
  const b=state[side].audioBuffer,sr=b.sampleRate,x=monoSamples(b);
  const from=Math.max(0,Math.floor(start*sr)),to=Math.min(x.length,Math.floor(end*sr));
  const frameLen=Math.round(sr*0.025),hop=Math.round(sr*0.010),vals=[];
  for(let p=from;p+frameLen<=to;p+=hop){
    let energy=0;for(let i=p;i<p+frameLen;i++)energy+=x[i]*x[i];
    if(Math.sqrt(energy/frameLen)<0.008)continue;
    const f=estimateFrameFormants(x.slice(p,p+frameLen),sr);if(f)vals.push(f);
  }
  if(!vals.length)return null;
  const avg=k=>vals.reduce((s,v)=>s+v[k],0)/vals.length;
  return {F1:avg('F1'),F2:avg('F2'),F3:avg('F3'),validFrames:vals.length,method:'LPC spectral-envelope peak estimate',sampleRate:sr};
}
$('analyzeWordIntervals').addEventListener('click',()=>{
  if(!state.wordIntervals.length){alert('Add examiner-verified word intervals first.');return;}
  let done=0;
  for(const w of state.wordIntervals){
    if(!state[w.side]?.audioBuffer)continue;
    w.formants=calculateWordFormants(w.side,w.start,w.end);if(w.formants)done++;
  }
  log('LPC formant analysis completed',{intervalCount:state.wordIntervals.length,intervals:state.wordIntervals.map(w=>({side:w.side,word:w.word,start:w.start,end:w.end,formants:w.formants}))});
  renderWordIntervals();
  alert(`Formant estimates calculated for ${done} of ${state.wordIntervals.length} word intervals. Review failed/short intervals manually.`);
});
$('compareAcoustic').addEventListener('click',()=>{
  const clue=norm($('acousticClue').value);if(!clue){alert('Enter a clue word.');return;}
  const q=state.wordIntervals.filter(w=>w.side==='Q'&&norm(w.word)===clue&&w.formants);
  const c=state.wordIntervals.filter(w=>w.side==='C'&&norm(w.word)===clue&&w.formants);
  const host=$('acousticComparison');
  if(!q.length||!c.length){host.innerHTML='<p class="muted">A measured, examiner-labelled interval for this exact clue word is required in both Q and C.</p>';return;}
  const rows=[];
  for(const a of q)for(const b of c){
    const delta={F1:Math.abs(a.formants.F1-b.formants.F1),F2:Math.abs(a.formants.F2-b.formants.F2),F3:Math.abs(a.formants.F3-b.formants.F3)};
    rows.push({a,b,delta});
  }
  host.innerHTML=rows.map((r,i)=>`<div class="comparison-row"><strong>Comparison ${i+1}: Q “${escapeHtml(r.a.word)}” ↔ C “${escapeHtml(r.b.word)}”</strong><br><small>Q ${fmtDuration(r.a.start)}–${fmtDuration(r.a.end)} · C ${fmtDuration(r.b.start)}–${fmtDuration(r.b.end)}</small><div class="metric-grid">${['F1','F2','F3'].map(k=>`<div class="metric">${k} absolute difference<b>${Math.round(r.delta[k])} Hz</b><small>Q ${Math.round(r.a.formants[k])} / C ${Math.round(r.b.formants[k])} Hz</small></div>`).join('')}</div><p class="muted">Descriptive formant differences only; not a calibrated similarity score or speaker identity conclusion.</p></div>`).join('');
  log('Q/C clue-word formant comparison',{clue:$('acousticClue').value,pairs:rows.length,results:rows.map(r=>({Q:{start:r.a.start,end:r.a.end,formants:r.a.formants},C:{start:r.b.start,end:r.b.end,formants:r.b.formants},absoluteDifferencesHz:r.delta}))});
});

function manifest(){return {case:caseInfo(),created:now(),evidence:['Q','C'].map(s=>state[s]?{role:s,name:state[s].name,sizeBytes:state[s].size,type:state[s].type,sha256:state[s].sha256,metadata:state[s].meta}:null),limitations:'Browser metadata reflects decoded audio; original bit depth/codec may not be available.'};}
$('exportManifest').addEventListener('click',()=>{download(new Blob([JSON.stringify(manifest(),null,2)],{type:'application/json'}),'Evidence_Manifest.json');log('Evidence manifest exported');});
function caseData(){return {case:caseInfo(),created:now(),evidence:manifest().evidence,transcripts:{Q:$('qTranscript').value,C:$('cTranscript').value,notes:$('transcriptNotes').value},clue:$('clueInput').value,candidates:state.hits,reviewNotes:$('reviewNotes').value,multiSpeechNotes:$('multiNotes').value,wordIntervals:state.wordIntervals,speechRegions:state.speechRegions,spectroNotes:$('spectroNotes').value,audit:state.audit,limitations:['Energy-based speech-region detection is not word detection','Word intervals are examiner-entered; automatic Marathi ASR/word alignment is not included','LPC F1/F2/F3 values are estimates and not speaker identity evidence','No automatic phonetic/MFCC-DTW full-recording clue scan','No speaker diarization']};}
$('makeJson').addEventListener('click',()=>{download(new Blob([JSON.stringify(caseData(),null,2)],{type:'application/json'}),'Forensic_Case_Export.json');log('Case JSON exported');});
$('makeAudit').addEventListener('click',()=>{download(new Blob([JSON.stringify(state.audit,null,2)],{type:'application/json'}),'Audit_Log.json');log('Audit log exported');});
$('makeCsv').addEventListener('click',()=>{const rows=[['Side','Candidate','Text similarity percent','Interpretation'],...state.hits.map(h=>[h.side,h.token,h.score,h.exact?'Exact written match':'Approximate written match'])];const csv=rows.map(r=>r.map(x=>'"'+String(x??'').replace(/"/g,'""')+'"').join(',')).join('\r\n');download(new Blob(['\uFEFF'+csv],{type:'text/csv;charset=utf-8'}),'Clue_Word_Candidates.csv');log('Candidate CSV exported');});

// Minimal OOXML DOCX writer using uncompressed ZIP entries; no external libraries or network.
const enc=new TextEncoder();
function crc32(bytes){let c=-1;for(const b of bytes){c^=b;for(let k=0;k<8;k++)c=(c>>>1)^((c&1)?0xEDB88320:0);}return (c^-1)>>>0;}
function u16(n){return [n&255,(n>>>8)&255];}function u32(n){return [n&255,(n>>>8)&255,(n>>>16)&255,(n>>>24)&255];}
function zipStore(entries){const local=[],central=[];let offset=0;for(const [name,data] of entries){const n=enc.encode(name),d=enc.encode(data),crc=crc32(d);const lh=new Uint8Array([...u32(0x04034b50),...u16(20),...u16(0x0800),...u16(0),...u16(0),...u16(0),...u32(crc),...u32(d.length),...u32(d.length),...u16(n.length),...u16(0),...n]);local.push(lh,d);const ch=new Uint8Array([...u32(0x02014b50),...u16(20),...u16(20),...u16(0x0800),...u16(0),...u16(0),...u16(0),...u32(crc),...u32(d.length),...u32(d.length),...u16(n.length),...u16(0),...u16(0),...u16(0),...u16(0),...u32(0),...u32(offset),...n]);central.push(ch);offset+=lh.length+d.length;}
const csize=central.reduce((a,b)=>a+b.length,0),count=entries.length;const end=new Uint8Array([...u32(0x06054b50),...u16(0),...u16(0),...u16(count),...u16(count),...u32(csize),...u32(offset),...u16(0)]);return new Blob([...local,...central,end],{type:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'});}
function xml(s){return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&apos;');}
function para(s,bold=false){return `<w:p><w:r>${bold?'<w:rPr><w:b/></w:rPr>':''}<w:t xml:space="preserve">${xml(s)}</w:t></w:r></w:p>`;}
function makeDocx(){const d=caseData(),lines=[];lines.push(para('MARATHI FORENSIC AUDIO EXAMINATION',true),para('CLUE-WORD DOCUMENTATION WORKSHEET',true),para('Case number: '+d.case.caseNumber),para('Examiner: '+d.case.examiner),para('Examination date: '+d.case.examinationDate),para(''));
for(const s of ['Q','C']){const e=d.evidence[s==='Q'?0:1];lines.push(para(s+' EVIDENCE',true),para('Filename: '+(e?.name||'Not supplied')),para('SHA-256: '+(e?.sha256||'Not supplied')),para('Size (bytes): '+(e?.sizeBytes??'Not supplied')),para('Duration: '+(e?.metadata?.duration!=null?fmtDuration(e.metadata.duration):'Not available')),para('Decoded sample rate: '+(e?.metadata?.sampleRate||'Not available')),para('Channels: '+(e?.metadata?.channels||'Not available')));}
lines.push(para('TRANSCRIPTION',true),para('Q transcript:'),para(d.transcripts.Q||'[Not entered]'),para('C transcript:'),para(d.transcripts.C||'[Not entered]'),para('Transcription notes: '+(d.transcripts.notes||'')),para('CLUE WORD SEARCH',true),para('Clue word / phrase: '+(d.clue||'[Not entered]')));
if(d.candidates.length){d.candidates.forEach((h,i)=>lines.push(para(`Candidate ${i+1}: ${h.side} — ${h.token} — ${h.score}% text similarity`),para('Audio start/end timestamps: Not generated by this version'),para('Examiner acceptance / rejection: ______________________________'),para('Listening observations: _______________________________________'),para('Spectrographic / formant observations: ________________________'),para('Multi-Speech V4 observations: _________________________________'),para('Examiner signature/date: ______________________________________')));}else lines.push(para('No text candidates recorded.'));
lines.push(para('VOICE SPECTROGRAPHIC / FORMANT ANALYSIS',true),para('Speech-region detection: short-time RMS energy VAD; regions are not word boundaries.'),para('Formant method: LPC spectral-envelope peak estimates; values are approximate and require validation.'),para('Examiner notes: '+(d.spectroNotes||'[No spectrographic notes entered]')));if(d.wordIntervals?.length){d.wordIntervals.forEach((w,i)=>{lines.push(para(`Word interval ${i+1}: ${w.side} — ${w.word} — ${fmtDuration(w.start)} to ${fmtDuration(w.end)}`));if(w.formants)lines.push(para(`Estimated F1: ${Math.round(w.formants.F1)} Hz; F2: ${Math.round(w.formants.F2)} Hz; F3: ${Math.round(w.formants.F3)} Hz; valid frames: ${w.formants.validFrames}`));else lines.push(para('Formant estimates: Not available / not calculated'));});}else lines.push(para('No word-level intervals entered.'));lines.push(para('EXAMINER REVIEW',true),para(d.reviewNotes||'[No review notes entered]'),para('MULTI-SPEECH V4 NOTES',true),para(d.multiSpeechNotes||'[No notes entered]'),para('LIMITATIONS',true),para('This build includes energy-based speech-region detection and examiner-entered word intervals with LPC-based F1/F2/F3 estimates. It does not include automatic Marathi ASR, automatic word alignment, full-recording phonetic clue search, MFCC-DTW matching, or speaker diarization.'),para('Text similarity is not acoustic similarity and does not establish speaker identity.'),para('The examiner must independently verify all evidence, processing and conclusions.'));
const documentXml=`<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${lines.join('')}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1000" w:right="1000" w:bottom="1000" w:left="1000"/></w:sectPr></w:body></w:document>`;
const types='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>';
const rels='<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
const blob=zipStore([['[Content_Types].xml',types],['_rels/.rels',rels],['word/document.xml',documentXml]]);
download(blob,'Clue_Word_Documentation.docx');log('DOCX worksheet generated');$('reportStatus').textContent='DOCX worksheet generated locally. Open it in Microsoft Word and verify its contents.';}
$('makeDocx').addEventListener('click',()=>{try{makeDocx();}catch(e){$('reportStatus').textContent='DOCX generation failed: '+e.message;log('DOCX generation failed',{error:e.message});}});
document.querySelectorAll('.tab').forEach(btn=>btn.addEventListener('click',()=>{document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('active',x===btn));document.querySelectorAll('.view').forEach(x=>x.classList.toggle('active',x.id===btn.dataset.tab));}));
$('examDate').value=new Date().toISOString().slice(0,10);
if('serviceWorker' in navigator){navigator.serviceWorker.register('./sw.js').then(()=>{$('swStatus').textContent='Registered';}).catch(()=>{$('swStatus').textContent='Unavailable (open online once)';});}else $('swStatus').textContent='Not supported';
$('cryptoStatus').textContent=crypto.subtle?'Available in secure context':'Requires HTTPS / secure context';
$('audioStatus').textContent=(window.AudioContext||window.webkitAudioContext)?'Web Audio API available':'Not supported';
let deferredPrompt=null;window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();deferredPrompt=e;$('installBtn').hidden=false;});$('installBtn').addEventListener('click',async()=>{if(!deferredPrompt)return;deferredPrompt.prompt();await deferredPrompt.userChoice;deferredPrompt=null;$('installBtn').hidden=true;});
log('Application opened',{userAgent:navigator.userAgent});
