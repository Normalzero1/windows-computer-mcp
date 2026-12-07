'use strict';
const flow=new URLSearchParams(location.search).get('flow');
const endpoint='/connect?flow='+encodeURIComponent(flow);
let waiting=false,finished=false;
async function call(url,body){const r=await fetch(url,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers:body?{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('#csrf').value}:{},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(10000)});const d=await r.json();if(!r.ok)throw Error(d.error||'신청 상태를 확인할 수 없습니다.');return d}
function message(text){document.querySelector('#status').textContent=text}
async function poll(){if(finished)return;try{const d=await call('/connect/status?flow='+encodeURIComponent(flow));document.querySelector('#error').textContent='';if(d.state==='approved'){finished=true;message('승인되었습니다. AI 프로그램으로 돌아갑니다.');location.replace(d.redirect);return}if(['denied','expired'].includes(d.state)){finished=true;message(d.state==='denied'?'신청이 거절되었습니다. 관리자에게 문의하세요.':'신청이 만료되었습니다. AI에서 인증을 다시 시작하세요.');document.querySelector('#enroll').hidden=true;return}if(d.state==='pending'){waiting=true;document.querySelector('#enroll').hidden=true;message('관리자 승인을 기다립니다. 신청한 닉네임을 관리자에게 알려주세요.')}if(waiting)setTimeout(poll,2000)}catch(e){document.querySelector('#error').textContent=e.message+' 새로고침하여 다시 확인하세요. 만료된 인증은 AI에서 다시 시작하세요.';finished=true}}
document.querySelector('#enroll').onsubmit=async e=>{e.preventDefault();const button=e.target.querySelector('button');button.disabled=true;document.querySelector('#error').textContent='';try{await call(endpoint,{name:document.querySelector('#nickname').value.trim()});waiting=true;await poll()}catch(e){document.querySelector('#error').textContent=e.message;button.disabled=false}};
poll();
