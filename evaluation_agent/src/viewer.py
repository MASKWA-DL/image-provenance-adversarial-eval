"""Shared HTML report assets."""
STYLE = """
:root{--ink:#192e38;--good:#007565;--bad:#a32e15;--warn:#8b5100;--faint:#566972}
*{box-sizing:border-box}body{margin:0;background:#f5f7f7;color:var(--ink);font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1110px;margin:auto;padding:38px 26px}header{padding-bottom:20px;border-bottom:2px solid var(--ink)}
h1,h2,p{margin:0}h1{font-size:30px;letter-spacing:1px}h2{font-size:20px;margin:30px 0 10px}
small,.note{color:var(--faint);font-size:13px}.lead{background:#102f3a;color:white;display:flex;gap:36px;align-items:center;padding:26px 30px;margin:24px 0;border-radius:12px}
.lead b{font-size:44px;font-weight:600;line-height:1.2}.lead div{min-width:200px}.lead p{color:#e6f4ef}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px 36px}.line{display:flex;justify-content:space-between;font-variant-numeric:tabular-nums}
.meter{display:flex;height:7px;background:#eab7a9;border-radius:4px;overflow:hidden;margin-top:5px}
.meter i{background:#008471}.meter u{background:repeating-linear-gradient(135deg,#abb8bd,#abb8bd 3px,#dce3e5 3px,#dce3e5 6px);margin-left:auto}
.issue{margin:8px 0;padding:12px 18px;border-left:4px solid currentColor;background:white}
.issue p,details p{color:var(--ink)}.pass{color:var(--good)}.fail{color:var(--bad)}.unknown,.partial{color:var(--warn)}
nav{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}button,select,input{padding:9px 13px;font:inherit;background:white;border:1px solid #a3b6be;border-radius:6px;color:inherit}
button,select,summary{cursor:pointer}button[aria-pressed=true]{background:#143e4c;color:white}input{flex:auto}
details{background:white;border-bottom:1px solid #dae3e6;padding:13px 14px}summary{display:grid;grid-template-columns:48px auto 80px 96px;gap:8px;align-items:center}
summary span:last-child{text-align:right}details[open]{background:#eef6f4}details[open] p{margin:9px 0 2px 56px;overflow-wrap:anywhere}
code{font-size:13px;overflow-wrap:anywhere}footer{margin-top:30px;border-top:1px solid #b5c6ca;padding-top:16px}
@media(max-width:700px){main{padding:20px 12px}.lead{display:block;padding:18px}.grid{grid-template-columns:1fr}.lead div{margin-bottom:10px}summary{grid-template-columns:36px auto 60px}summary span:last-child{grid-column:2;text-align:left}details[open] p{margin-left:0}h1{font-size:23px}}
@media print{nav{display:none}.lead,.lead p{color:black}details{break-inside:avoid}}
"""
SCRIPT = """
const rows=Array.from(document.querySelectorAll('details')),q=document.querySelector('input'),group=document.querySelector('select'),toggle=document.querySelector('button');
function filter(){
 let count=0;
 for(let r of rows){
  r.hidden=(group.value && group.value!==r.dataset.group) ||
    (toggle.ariaPressed==='true' && r.dataset.state==='pass') ||
    !r.textContent.toLowerCase().includes(q.value.trim().toLowerCase());
  if(!r.hidden)count++;
 }
 document.querySelector('output').textContent='显示 '+count+' / '+rows.length+' 项';
}
toggle.onclick=()=>{toggle.ariaPressed=toggle.ariaPressed==='true'?'false':'true';filter()};
group.onchange=filter;q.oninput=filter;filter();
"""

