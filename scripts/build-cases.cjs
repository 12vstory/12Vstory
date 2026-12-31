// Run from repository root after the Naver sync. No external packages needed.
'use strict';
const fs=require('node:fs'), assert=require('node:assert/strict');
const read=f=>fs.readFileSync(f,'utf8').replace(/\r\n/g,'\n');
const write=(f,s)=>fs.writeFileSync(f,s,'utf8');
const base='https://12vstory.github.io/12Vstory/';
const location={href:base};
const data=JSON.parse(read('assets/naver-works.json'));
assert(Array.isArray(data)&&data.length>0);
const ids=new Set();
for(const w of data){
  assert(/^naver-\d+$/.test(w.id)&&!ids.has(w.id)&&w.title.trim(),'Invalid or duplicate case');
  ids.add(w.id);
}
const pathFor=id=>'cases/'+id+'.html';
const template=read('work.html').replace(/<script id="case-route">[\s\S]*?<\/script>\n?/,'').replace(", {send_page_view:false}","");
const parts=(from,to)=>{const i=template.indexOf(from),j=template.indexOf(to,i+1);assert(i>=0&&j>i,from);return template.slice(i,j)};
const swap=(s,a,b)=>{assert(typeof a==='string'?s.includes(a):a.test(s),String(a));return s.replace(a,()=>b)};
const linkCases=s=>s.replace(/work\.html\?id=\$\{encodeURIComponent\((\w+)\.id\)\}/g,(_,key)=>'cases/${'+key+'.id}.html')
  .replaceAll("work.html?id='+encodeURIComponent(w.id)","cases/'+encodeURIComponent(w.id)+'.html'");
const section=parts('const TALK=', 'function loadWorks(');
const content=parts('const p=photos(w),blog=', ';bindImages(root)').replace('updateMeta(w,p);','').replace('root.innerHTML=', 'return ');
const viewer=parts('function bindImages(', 'async function init(');
// Reuse only the repository's rendering functions. Blog content is passed as data.
const render=require('node:vm').compileFunction(section+'\n'+
  'return {esc,title,photos,shortSummary,body(w,data){'+content+'}}',
  ['location','URL'])(location,URL);
const {esc,title,photos,shortSummary}=render;
let frame=template.slice(0,template.indexOf('const DATA_PATHS='));
assert(frame.trimEnd().endsWith("'use strict';"));
frame=frame.replace('<meta charset="utf-8">','').replace('<head>','<head>\n<meta charset="utf-8">\n<base href="/12Vstory/">\n<!--CASE-HEAD-->')
 .replace(/<title>.*?<\/title>|<meta (?:name="description"|property="og:[^"]+") [^>]*>/g,'');
frame=swap(frame,/<main class="wrap" id="detail">.*?<\/main>/,'<main class="wrap" id="detail"><!--CASE-BODY--></main>');
const seoTitle=w=>title(w).replace(/^\[?일산 파주 운정 김포 고양\]\s*|\s*\[일산 파주 운정 김포 고양\]\s*$/g,'').replace(/\s+/g,' ').trim()||title(w);
const unique=new Set();
const gallery=[];
fs.mkdirSync('cases',{recursive:true});
for(const w of data){
  const file=pathFor(w.id), url=base+file, p=photos(w);
  let name=seoTitle(w);
  if(unique.has(name)) name+=' · '+w.date+' '+w.id.slice(-5);
  assert(!unique.has(name));unique.add(name);
  const t=esc(name+' | 일산 12볼트스토리');
  const desc=esc(Array.from((shortSummary(w)||w.description||name).replace(/\s+/g,' ')).slice(0,155).join(''));
  const meta=['<title>'+t+'</title>','<link rel="canonical" href="'+url+'">',
    '<meta name="description" content="'+desc+'">',
    ...Object.entries({type:'article',site_name:'12V STORY',title:t,description:desc,url,image:p[0]?.src?esc(p[0].src):''})
      .filter(([,v])=>v).map(([k,v])=>'<meta property="og:'+k+'" content="'+v+'">')].join('\n');
  const body=render.body(w,data).replace(/href="work\.html\?id=(naver-\d+)"/g,(_,id)=>'href="'+pathFor(id)+'"');
  const script=viewer+'\nbindImages(document.getElementById("detail"));\n'+
    'const pictures='+JSON.stringify(p).replaceAll('<','\\u003c')+';\nif(pictures.length)bindViewer(pictures);\n</script></body></html>';
  const page=frame.replace('<!--CASE-HEAD-->',()=>meta).replace('<!--CASE-BODY-->',()=>body)+script;
  assert(page.includes('<h1>')&&page.indexOf('<title>')<page.indexOf('gtag(')&&page.includes('작업 내용'));
  assert.equal((body.match(/ data-photo="/g)||[]).length,p.length,file);
  write(file,page);
  gallery.push('<a class="work-card" href="'+file+'"><div class="work-body"><h3>'+esc(name)+'</h3></div></a>');
}

const pages=['index.html','works.html','side-mirror.html','allinone-carplay.html','blackbox.html','rear-camera.html','opticglass.html','oem.html'];
for(const file of pages){
  let s=linkCases(read(file));
  if(file==='works.html'){
    s=swap(s,/<div class="work-grid" id="gallery">(?:<!--cases-start-->[\s\S]*?<!--cases-end-->)?<\/div>/,
       '<div class="work-grid" id="gallery"><!--cases-start-->'+gallery.join('\n')+'<!--cases-end--></div>');
  }
  assert(!s.includes('work.html?id='),file);
  write(file,s);
}
// Preserve existing bookmarks. Redirect only IDs with an actual published file.
const archived=fs.readdirSync('cases').filter(f=>/^naver-\d+\.html$/.test(f)).sort();
const legacy='<script id="case-route">\n{const id=new URLSearchParams(location.search).get("id");'+
 'if('+JSON.stringify(archived)+'.includes(id+".html"))location.replace("cases/"+id+".html"+location.hash);}\n</script>';
let old=template.replace(/<script id="case-route">[\s\S]*?<\/script>\n?/,'');
old=swap(old,'<!-- Google Analytics GA4 -->',legacy+'\n<!-- Google Analytics GA4 -->');
old=old.replace(/gtag\('config', 'G-DB5LZDFS4L'\);/,"gtag('config', 'G-DB5LZDFS4L', {send_page_view:false});");
write('work.html',old);
const urls=[...pages.map(f=>f==='index.html'?'':f),...archived.map(f=>'cases/'+f)];
write('sitemap.xml','<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'+
 urls.map(f=>'  <url><loc>'+base+f+'</loc></url>').join('\n')+'\n</urlset>\n');
console.log(unique.size+' unique cases, '+urls.length+' sitemap URLs');
