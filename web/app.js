'use strict';
const $=id=>document.getElementById(id);
const paths={
 globe:'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
 lab:'<path d="M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8"/>',
 play:'<path fill="currentColor" d="M6 4q0-1 1 0l12 7q1 1 0 2L7 20q-1 1-1 0Z"/>',
 book:'<path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14"/>',
 reset:'<path d="M3 5v6h6M3 11a9 9 0 1 1 2 7"/>',
 wallet:'<rect x="3" y="6" width="18" height="14" rx="3"/><path d="M3 10V6q0-2 3-2l11-2v4m4 5h-5a2 2 0 0 0 0 4h5"/>',
 token:'<path d="M12 2 3 7v10l9 5 9-5V7L12 2Zm0 20V12L3 7m9 5 9-5"/>',
 flow:'<circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h10a3 3 0 1 1 0 6H7a3 3 0 1 0 0 6h10"/>',
 down:'<path d="m6 9 6 6 6-6"/>',bolt:'<path d="M14 2 4 14h7l-1 8 10-12h-7z"/>',
 download:'<path d="M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5"/>',
 close:'<path d="m6 6 12 12M18 6 6 18"/>',
 shield:'<path d="M12 2 3 6v5q0 7 9 11 9-4 9-11V6L12 2ZM8 12l3 3 5-6"/>',
 ok:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
 deny:'<circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/>'
};
const icon=k=>'<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+paths[k]+'</svg>';
document.querySelectorAll('[data-i]').forEach(el=>el.innerHTML=icon(el.dataset.i));
const names=['Nova','Ember'];
let pt=new URLSearchParams(location.search).get('lang')==='pt',chosen=0,spent=[0,0],revoked=[false,false],historyLog=[],tour=0,invalid=false;
const t=(en,br)=>pt?br:en;
const reason=code=>({
 ok:t('All issuer checks passed.','O emissor aprovou todos os requisitos.'),
 revoke:t('The holder revoked this mandate. The other agent keeps its access.','O titular revogou este mandato. O outro agente continua com acesso.'),
 revoked:t('Mandate revoked. The shared gateway cannot override the holder.','Mandato revogado. O intermediário não pode substituir a decisão do titular.'),
 scope:t('Vega is verified, but only Atlas is named in this mandate.','Vega é elegível, mas o mandato só permite o Fundo Atlas.'),
 cap:t('This transfer would exceed the 200 RWA cumulative limit.','A transferência ultrapassaria o limite acumulado de 200 RWA.'),
 issuer:t('The issuer suspended Atlas. Even a valid mandate cannot override this.','O emissor suspendeu o Fundo Atlas. Mesmo um mandato válido não permite esta transferência.')
})[code];
const outcome=c=>c==='ok'?t('Approved','Aprovada'):c==='revoke'?t('Revoked','Revogado'):t('Blocked','Bloqueada');
const balance=()=>1000-spent[0]-spent[1];
const avatar=a=>'<span class="'+(a?'orange':'')+'"><span class="avatar"></span></span>';
function entry(log){
 const {id,code,n,to}=log;
 return names[id]+(code==='revoke'?' · '+t('Mandate','Mandato')+' M-0'+(id+1):' · '+n+' RWA · '+(to===1?'Vega':'Atlas'));
}
function draw(){
 $('balance').textContent=balance().toLocaleString(pt?'pt-BR':'en-US')+' RWA';
 $('agents').innerHTML=names.map((name,a)=>'<button aria-pressed="'+(chosen===a)+'" data-agent="'+a+'" class="agent '+(a?'orange':'')+'">'+avatar(a)+'<span><b>'+name+'</b><small>'+spent[a]+' / 200 RWA '+t('used','usados')+'</small></span><span class="tag end '+(revoked[a]?'neg':'')+'">'+(revoked[a]?t('Revoked','Revogado'):t('Active','Ativo'))+'</span><span class="radio"></span></button>').join('');
 $('revoke').disabled=revoked[chosen];
 $('revoke').textContent=revoked[chosen]?t('Revoked','Revogado'):t('Revoke ','Revogar ')+names[chosen];
 $('export').disabled=!historyLog.length;
 $('list').innerHTML=historyLog.length?historyLog.slice().reverse().map(h=>'<div class="item row"><span class="num">#'+h.step+'</span>'+avatar(h.id)+'<div><b>'+entry(h)+'</b><p>'+reason(h.code)+'</p></div><strong class="end '+(h.code==='ok'?'':'neg')+'" style="'+(h.code==='ok'?'color:var(--green)':'')+'">'+outcome(h.code)+'</strong></div>').join(''):'<p class="empty">'+t('Simulate a transfer to see the issuer’s decision here.','Simule uma transferência para ver a decisão do emissor.')+'</p>';
 const last=historyLog.at(-1);
 const box=$('result');
 box.className='result row';
 if(invalid){box.innerHTML='<i>'+icon('deny')+'</i><div>'+t('Enter a whole number between 1 and 1,000.','Digite um número inteiro entre 1 e 1.000.')+'</div>';box.classList.add('neg');}
 else if(last){
 const ok=last.code==='ok';box.classList.add(ok?'ok':'neg');
 box.innerHTML='<i>'+icon(ok?'ok':'deny')+'</i><div><b>'+t('Last action','Última ação')+' · '+outcome(last.code)+' · '+entry(last)+'</b><p>'+reason(last.code)+' '+(ok?t('New balance','Novo saldo')+' '+last.balance+' RWA.':t('Balance unchanged.','Saldo inalterado.'))+'</p></div>';
 }else box.innerHTML='<i>'+icon('shield')+'</i><div><b>'+t('Ready to simulate','Pronto para simular')+'</b><p>'+t('Each agent can transfer up to 200 RWA in total to Atlas Fund while it remains eligible.','Cada agente pode transferir até 200 RWA no total ao Fundo Atlas enquanto ele for elegível.')+'</p></div>';
 drawTour();
}
function record(code,n=0,to=0){
 invalid=false;historyLog.push({step:historyLog.length+1,id:chosen,agent:names[chosen],mandate:'M-0'+(chosen+1),code,n,to,recipient:n?(to===1?'Vega':'Atlas'):null,balance:balance(),spent:[...spent]});draw();
}
function send(){
 const n=Number($('amount').value),to=Number($('recipient').value);
 if(!Number.isInteger(n)||n<1||n>1000){invalid=true;draw();$('amount').focus();return;}
 const code=to===2?'issuer':revoked[chosen]?'revoked':to===1?'scope':spent[chosen]+n>200?'cap':'ok';
 if(code==='ok')spent[chosen]+=n;
 record(code,n,to);
}
function revoke(){if(!revoked[chosen]){revoked[chosen]=true;record('revoke');}}
function reset(){
 invalid=false;tour=0;spent=[0,0];revoked=[false,false];historyLog=[];chosen=0;$('recipient').value='0';$('amount').value='50';draw();
}
function drawTour(){
 $('tour').hidden=!tour;
 if(!tour)return;
 const steps=[
 t('Nova transferred 50 RWA. Now try Ember through the same gateway.','Nova transferiu 50 RWA. Agora teste Ember pelo mesmo intermediário.'),
 t('Both agents succeeded. Revoke only Ember’s mandate.','Os dois transferiram. Revogue apenas o mandato de Ember.'),
 t('Ember lost access. Repeat the exact same request.','Ember perdeu o acesso. Repita o mesmo pedido.'),
 t('Ember was blocked. Can Nova still move 50 RWA?','Ember foi bloqueado. Nova ainda consegue transferir 50 RWA?'),
 t('Nova succeeded. Three transfers settled in the simulation, with 850 RWA left. Ember remains blocked.','Nova conseguiu. A simulação aprovou três transferências, com saldo de 850 RWA. Ember continua bloqueado.')];
 const labels=[t('Try Ember','Testar Ember'),t('Revoke mandate','Revogar mandato'),t('Retry Ember','Repetir Ember'),t('Try Nova','Testar Nova'),t('Finish','Concluir')];
 $('tour').innerHTML='<div class="row"><div><b>'+t('Guided demo','Demonstração')+' · '+tour+' / 5</b><p>'+steps[tour-1]+'</p></div><button class="primary end" id="next">'+labels[tour-1]+'</button>'+(tour===5?'':'<button class="plain" id="exit">'+t('Exit','Sair')+'</button>')+'</div>';
 $('next').onclick=advance;
 if($('exit'))$('exit').onclick=()=>{tour=0;draw()};
}
function advance(){
 if(tour===5){tour=0;draw();$('activity').scrollIntoView();return;}
 tour++;chosen=tour===1||tour===5?0:1;
 if(tour===3)revoke();else send();
 $('next').focus({preventScroll:true});
}
$('agents').onclick=e=>{
 const b=e.target.closest('[data-agent]');if(!b)return;
 tour=0;chosen=Number(b.dataset.agent);invalid=false;draw();$('agents').children[chosen].focus({preventScroll:true});
};
['amount','recipient'].forEach(k=>$(k).oninput=()=>{tour=0;invalid=false;draw()});
$('send').onclick=()=>{tour=0;send();if(!invalid)$('result').scrollIntoView({block:'nearest'})};
$('revoke').onclick=()=>{tour=0;revoke();$('result').scrollIntoView({block:'nearest'})};
$('reset').onclick=reset;
$('play').onclick=()=>{
 if(historyLog.length&&!confirm(t('Start the guided demo with a fresh activity log?','Reiniciar o histórico para começar a demonstração?')))return;
 reset();advance();$('simulator').scrollIntoView();
};
$('export').onclick=()=>{
 const url=URL.createObjectURL(new Blob([JSON.stringify({mode:'browser-simulation',network:null,openingBalance:1000,asset:'RWA',log:historyLog},null,2)],{type:'application/json'}));
 const link=document.createElement('a');link.href=url;link.download='mandate-simulation.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
};
function modal(title,body){$('modalTitle').textContent=title;$('content').innerHTML=body;$('modal').showModal();}
$('close').onclick=()=>$('modal').close();
document.querySelectorAll('[data-how]').forEach(el=>el.onclick=()=>modal(t('How it works','Como funciona'),t(
 '<h3>One holder, two mandates</h3><p>A holder grants Nova and Ember permission to transfer up to 200 shares each to Atlas Fund. The gateway can move 400 shares in total. RWA is a fictional token.</p><h3>Why the gateway matters</h3><p>Both agents use the same contract. In a delegated SEP-57 transfer, the issuer sees that contract as the spender. This alone cannot tell the agents apart.</p><h3>A separate issuer check</h3><p>In our Rust experiment the gateway selects a mandate. The issuer checks its status, recipient and budget, then requires authorization from the registered agent for that specific transfer. The token also checks both parties’ eligibility.</p><h3>Try it</h3><p>Revoke Ember, retry the transfer, then switch to Nova. Use Reset to start over. The browser models these decisions with fictional agents. No live AI, signatures or network transactions run here.</p>',
 '<h3>Um titular, dois mandatos</h3><p>O titular permite que Nova e Ember transfiram até 200 cotas cada ao Fundo Atlas. O intermediário pode movimentar 400 cotas no total. RWA é um token fictício.</p><h3>Por que separar os agentes?</h3><p>Ambos usam o mesmo contrato. Na transferência delegada SEP-57, o emissor vê esse contrato como delegado. O endereço sozinho não distingue os agentes.</p><h3>Verificação pelo emissor</h3><p>No experimento em Rust, o intermediário indica o mandato. O emissor verifica sua validade, o destino e o limite, depois exige autorização do agente registrado para aquela transferência. O token verifica também a elegibilidade das duas partes.</p><h3>Experimente</h3><p>Revogue Ember, repita o pedido e depois teste Nova. Use Reiniciar para recomeçar. O navegador simula as decisões com agentes fictícios, sem IA ao vivo, assinaturas ou transações de rede.</p>')+'<a href="https://github.com/stellar/stellar-protocol/blob/master/ecosystem/sep-0057.md" target="_blank" rel="noopener">SEP-57 · Stellar</a>'));
$('report').onclick=()=>{
 const checks=[
 'Two agents, selective revocation|Dois agentes e revogação seletiva','Wrong agent|Agente incorreto','Amount substitution|Alteração da quantidade','Stale sequence|Reuso de sequência','Verified recipient outside mandate|Destinatário elegível fora do mandato','Issuer veto|Veto do emissor','Expiry with active allowance|Mandato vencido com limite disponível','Cumulative cap|Limite acumulado','Missing agent authorization|Sem autorização do agente','Alternate spender with allowance|Outro delegado com limite disponível','Absent or incorrect signer|Assinante ausente ou incorreto','Signed amount and replay|Valor assinado e repetição','Expired authorization|Autorização expirada','Both grant approvals|Dupla aprovação do mandato','Presigned order and revocation control|Ordem pré-assinada e controle de revogação','Host signature check|Verificação de assinatura pelo host'];
 modal(t('Local test report','Relatório de testes locais'),'<h3 style="color:var(--green)">16 / 16 '+t('passed','aprovados')+'</h3><p>'+t('Recorded Rust test run · Dec 22, 2026. Soroban SDK 28.0.0 and OpenZeppelin stellar-tokens 0.8.0. 10 mock cases and 6 signed cases, a custom gateway and a test identity verifier. These tests run separately from the browser. No Testnet deployment.','Execução em Rust de 22/12/2026. Soroban SDK 28.0.0 e OpenZeppelin stellar-tokens 0.8.0. 10 casos simulados e 6 com assinaturas, intermediário próprio e verificador de teste. Os testes rodam fora do navegador. Sem implantação na Testnet.')+'</p>'+checks.map(c=>'<div class="row check"><i>'+icon('ok')+'</i>'+t(...c.split('|'))+'</div>').join('')+'<p><a href="tests.txt" target="_blank" rel="noopener">'+t('View recorded output','Ver saída dos testes')+'</a></p>');
};
function translate(){
 document.documentElement.lang=pt?'pt-BR':'en';
 document.querySelectorAll('[data-t]').forEach(el=>el.textContent=t(...el.dataset.t.split('|')));
 $('language').innerHTML=icon('globe')+t('EN','PT');
 $('language').ariaLabel=t('Mudar para português','Switch to English');draw();
}
$('language').onclick=()=>{pt=!pt;translate()};
translate();
