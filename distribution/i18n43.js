/* XCE locale dictionary is injected by the bundled Launcher, no remote interpreter. */
(()=>{
"use strict";
const choices=['vi','en','zh-Hans'];
const lang=()=>window.xceLocale||'vi';
const $=id=>document.getElementById(id);
const labels=(key,values={})=>{
 const dictionary=window.XCE_LOCALES||{}, table=dictionary[lang()]||dictionary.en||{};
 return (table[key]??dictionary.en?.[key]??key).replace(/\{(\w+)\}/g,(_,x)=>values[x]??'{'+x+'}');
};
const phrase=(en,vi=en)=>{
 const key=(window.XCE_LEGACY||{})[en];
 return key?labels(key):(lang()==='vi'?vi:en);
};
window.xceT=labels;window.xcePhrase=phrase;
function visible(){
 document.documentElement.lang=lang();
 if($('locale')){$('locale').value=lang();$('locale').setAttribute('aria-label',labels('language.label'))}
 document.querySelectorAll('[data-en]').forEach(e=>{e.dataset.vi??=e.textContent;e.textContent=phrase(e.dataset.en,e.dataset.vi)});
 document.querySelectorAll('[data-t]').forEach(e=>{let [vi,en=vi]=e.dataset.t.split('|');e.textContent=phrase(en,vi)});
 document.querySelectorAll('[data-xce-key]').forEach(e=>{e.textContent=labels(e.dataset.xceKey)});
 document.querySelectorAll('[data-xce-alt]').forEach(e=>{e.setAttribute('alt',labels(e.dataset.xceAlt))});
 document.querySelectorAll('[data-xce-aria]').forEach(e=>{e.setAttribute('aria-label',labels(e.dataset.xceAria))});
}
window.xceLocaleConnect=async function(call,update){
 try{const r=await call('locale-get');window.xceLocale=choices.includes(r.locale)?r.locale:'vi'}
 catch{try{window.xceLocale=choices.includes(localStorage.getItem('xce.locale'))?localStorage.getItem('xce.locale'):'vi'}catch{}}
 visible();update?.();
 if(!$('locale'))return;
 $('locale').onchange=async()=>{
  const l=$('locale').value;
  if(!choices.includes(l))return;
  try{const r=await call('locale-set',{locale:l});if(r.locale!==l)throw new Error('locale');}catch{ /* allow standalone only */ }
  window.xceLocale=l;
  try{localStorage.setItem('xce.locale',l)}catch{}
  visible();update?.();
 };
};
window.xceLocalePaint=visible;
})();
