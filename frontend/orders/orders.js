const el = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const clientScope = params.get('client_id');
const enquiryScope = params.get('enquiry_id');
const DEFAULT_BULK_DESCRIPTION = 'Electrical and Electronic Spare Parts\n\nA lot of Annexure-1';
if(params.get('embedded')==='1')document.body.classList.add('embedded');
const headerFields = ['order_date','po_reference','pi_reference','delivery_terms','delivery_time','dispatch_method','currency','destination','shipping_charges','bank_charges'];
const addressFields = ['line1','line2','city','state','postal_code','country'];
let page=1, pages=0;
let current=null, editing=null, editingLine=null, clientData=null;
let canEditPIReference=false, editingCatalogLocked=false;
let detailVersion=0;
let formVersion=0;
let commercialInputs=[],savingCommercial=false;
let statusOrder=null,statusSaving=false;
function updateOrderStatusUI(order){
  statusOrder=order;
  const canChange=Boolean(order?.can_edit&&order.status!=='cancelled');
  for(const id of ['composerStatus','toggleOrderStatus']){
    el(id).hidden=!canChange||params.get('embedded')==='1';
    el(id).disabled=statusSaving;
    el(id).textContent=order?.status==='completed'?'Move to pending':'Complete';
    el(id).title='Generating a PI automatically marks this order complete.';
  }
  if(params.get('embedded')==='1')window.parent.postMessage({type:'amt-order-state',order:order?{id:order.id,status:order.status,can_edit:canChange}:null,busy:statusSaving},location.origin);
}
async function toggleOrderCompletion(){
  if(!statusOrder?.can_edit||statusOrder.status==='cancelled'||statusSaving)return;
  const orderId=statusOrder.id,target=statusOrder.status==='completed'?'draft':'completed';
  statusSaving=true;updateOrderStatusUI(statusOrder);
  try{
    const result=await api(`/api/orders/${orderId}/status`,json('PUT',{status:target}));
    if(statusOrder?.id!==orderId)return;
    if(current?.order.id===orderId)current.order.status=result.order.status;
    updateOrderStatusUI(result.order);
    if(current?.order.id===orderId)el('detailAccess').textContent=`${result.order.status==='completed'?'Complete':'Pending'} / ${current.order.currency} / Editable`;
    await load();message(target==='completed'?'PI moved to Completed PI.':'PI moved to Pending PI.');
  }catch(error){message(error.message,true);}
  finally{statusSaving=false;updateOrderStatusUI(statusOrder);}
}
el('composerStatus').onclick=toggleOrderCompletion;el('toggleOrderStatus').onclick=toggleOrderCompletion;
window.addEventListener('message',event=>{
  if(params.get('embedded')==='1'&&event.origin===location.origin&&event.source===window.parent&&event.data?.type==='amt-order-toggle-status')toggleOrderCompletion();
});
function updateComposer(){
  for(const prefix of ['buyer','notify']){
    el(prefix+'Summary').textContent=el(prefix+'_same').checked?'Same as consignee':el(prefix+'_text').value.trim()||'No address added yet';
  }
}
function openPartyEditor(prefix,open){
  el(prefix+'Editor').hidden=!open;
  el(prefix+'Summary').hidden=open;
  el(prefix+'Toggle').setAttribute('aria-expanded',String(open));
  el(prefix+'Toggle').textContent=open?'Hide details':'Review / edit';
}
function resetComposer(){
  el('formError').hidden=true;
  el('cancel').hidden=params.get('embedded')==='1';
  el('referenceHint').textContent=(clientData.lead.company||clientData.lead.name)+' · '+(editing===null?'Reference created on save.':el('referenceHint').textContent);
  for(const prefix of ['buyer','notify'])openPartyEditor(prefix,!el(prefix+'_same').checked);
  el('editingItemsHint').hidden=editing===null;
  el('save').textContent=editing===null?'Save draft':'Save changes';
  el('saveHint').textContent=editing===null?'Progress is saved when you choose Save draft.':'Changes are saved when you choose Save changes.';
  el('manualToggle').hidden=false;
  updateComposer();
}
function revealInvalidControl(control){
  for(let parent=control.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;
  control.focus();control.reportValidity();
}
el('orderForm').oninput=()=>{el('formError').hidden=true;updateComposer();};
el('orderForm').onchange=updateComposer;
for(const prefix of ['buyer','notify'])el(prefix+'Toggle').onclick=()=>{
  openPartyEditor(prefix,el(prefix+'Editor').hidden);
  if(!el(prefix+'Editor').hidden)el(prefix+'_primary').focus();
};
function message(text,error=false){
  if(window.skuFeedback){el('message').textContent='';window.skuFeedback.show(text,error);return;}
  el('message').textContent=text;el('message').className=error?'error':'';
}
async function api(url,options={}) {
  const finish=window.skuFeedback?.startRequest(url,options);
  try{
  const response=await fetch(url,options);
  let data=null;
  try{data=await response.json();}catch{ /* An upstream error page may be HTML. */ }
  if(!response.ok){
    if([401,403,404].includes(response.status)){el('editor').hidden=true;el('detail').hidden=true;}
    const error=new Error(data?.error||`Request failed (HTTP ${response.status}). Please try again or contact support.`);error.details=data;throw error;
  }
  if(!data)throw new Error('The server returned an unexpected response. Please try again.');
  return data;
  }finally{finish?.();}
}
const json = (method,data) => ({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function formattedAmount(value){
  const [whole,decimal='']=String(value??'0').split('.');
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g,',')+'.'+decimal.padEnd(2,'0');
}
function compactDiscountNumber(value){return Number(Number(value).toFixed(6)).toString();}
function roundedDiscountPrice(value){return el('discountRoundToTen').checked?Math.floor(value/10+0.5)*10:value;}
let discountChoices=[];
let discountPriceInputs=[];
let discountRowInputs=[];
let maximumDiscountPercent=null, discountLimitRequest=0;
function showDiscountLimit(){
  if(maximumDiscountPercent===null)return;
  el('discountLimitHint').textContent=`Discount must not exceed ${maximumDiscountPercent}%. `+
    (el('discountType').value==='amount'
      ?'The amount entered must stay within this percentage of the eligible item amount, before shipping and tax.'
      :'This is the maximum discount allowed by your administrator.');
}
function clearDiscountError(){
  el('discountValue').removeAttribute('aria-invalid');
  el('discountError').hidden=true;
  el('discountError').textContent='';
}
function showDiscountError(text,focus=false){
  el('discountError').textContent=text;
  el('discountError').hidden=false;
  el('discountValue').setAttribute('aria-invalid','true');
  if(focus){
    el('discountValue').focus();
    el('discountValue').scrollIntoView({block:'center',behavior:'smooth'});
  }
}
el('discountValue').setAttribute('aria-describedby','discountLimitHint discountHint discountError');
el('discountValue').oninput=()=>{
  clearDiscountError();
  if(el('discountType').value==='percent'&&maximumDiscountPercent!==null&&
      Number(el('discountValue').value)>Number(maximumDiscountPercent)){
    showDiscountError(`Discount must not exceed ${maximumDiscountPercent}%. Enter a lower discount.`);
  }
};
function updateDiscountSelection(){
  const selected=discountChoices.filter(input=>input.checked).length;
  el('discountSelectionCount').textContent=selected?`${selected} of ${discountChoices.length} items selected`:
    el('discountScope').value==='single'?'Select one item to discount.':'Select the items you want to discount.';
}
function discountControls(){
  const amount=el('discountType').value==='amount',total=el('discountScope').value==='total',shared=el('discountMethod').value==='shared';
  el('discountType').closest('.form-field').hidden=total;el('discountValue').closest('.form-field').hidden=!(total||shared);el('discountValue').required=total||shared;
  el('discountMethod').closest('.form-field').hidden=total;
  el('discountType').closest('div').querySelector('label').textContent='Give discount by';
  el('discountValueLabel').textContent=amount?`Discount (${current.order.currency}${total?' total':' per unit'})`:'Discount (%)';
  el('discountValue').max='999999999.99';
  showDiscountLimit();
  el('discountSkus').hidden=el('discountScope').value==='total';
  el('discountHint').textContent=total?'Deducted once from the goods subtotal, before shipping and GST.':shared?'The same percentage or amount applies to each selected SKU. Final prices are calculated and read-only.':'Enter a discount for each selected SKU. Final prices are calculated and read-only.';
  for(const input of discountChoices){input.type=el('discountScope').value==='single'?'radio':'checkbox';input.disabled=el('discountScope').value==='all';input.checked=el('discountScope').value==='all';}
  for(const target of discountPriceInputs)target.required=false;
  for(const input of discountRowInputs)input.readOnly=false;
  const headers=el('discountSkuChoices').querySelectorAll('thead th');if(headers.length===4)headers[2].textContent=amount?`Discount (${current.order.currency} / unit)`:'Discount (%)';
  el('discountSkuLegend').textContent='Set discounts for each SKU';
  updateDiscountSelection();
}
function updateSharedDiscountPrices(){
  if(el('discountMethod').value!=='shared'||el('discountScope').value==='total')return;
  const amount=el('discountType').value==='amount',value=Number(el('discountValue').value||0);
  if(!amount&&maximumDiscountPercent!==null&&value>Number(maximumDiscountPercent)){showDiscountError(`Discount must not exceed ${maximumDiscountPercent}%.`);return;}
  for(let index=0;index<discountPriceInputs.length;index++){const target=discountPriceInputs[index],rowInput=discountRowInputs[index],original=Number(target.dataset.original);const off=amount?value:original*value/100;const price=Math.max(0,original-off);rowInput.value=amount?value.toFixed(2):compactDiscountNumber(value);target.value=roundedDiscountPrice(price).toFixed(2);target.dataset.sharedTarget=target.value;}
}
el('discountType').onchange=()=>{clearDiscountError();const previous=el('discountType').dataset.previous||el('discountType').value,next=el('discountType').value;if(el('discountMethod').value==='shared'&&el('discountScope').value!=='total'){const original=Number(discountPriceInputs[0]?.dataset.original||0),raw=Number(el('discountValue').value||0),off=previous==='amount'?raw:original*raw/100;el('discountValue').value=next==='amount'?off.toFixed(2):compactDiscountNumber(original?off/original*100:0);}else for(let i=0;i<discountPriceInputs.length;i++){const row=discountRowInputs[i],original=Number(discountPriceInputs[i].dataset.original),raw=Number(row.value||0),off=previous==='amount'?raw:original*raw/100;row.value=next==='amount'?off.toFixed(2):compactDiscountNumber(original?off/original*100:0);}el('discountType').dataset.previous=next;discountControls();updateSharedDiscountPrices();};el('discountValue').oninput=()=>{clearDiscountError();updateSharedDiscountPrices();};
el('discountRoundToTen').onchange=()=>{for(let i=0;i<discountPriceInputs.length;i++){const target=discountPriceInputs[i],row=discountRowInputs[i],original=Number(target.dataset.original),off=Number(row.value||0),amount=el('discountType').value==='amount',pct=amount?(off/original*100):off;target.value=roundedDiscountPrice(Math.max(0,original*(1-pct/100))).toFixed(2);}};
el('discountMethod').onchange=()=>{clearDiscountError();discountControls();updateSharedDiscountPrices();};
el('discountScope').onchange=()=>{clearDiscountError();for(const input of discountChoices)input.checked=false;discountControls();};
el('giveDiscount').onclick=()=>{
  const limitRequest=++discountLimitRequest;
  maximumDiscountPercent=null;clearDiscountError();
  el('discountLimitHint').textContent='Loading the maximum allowed discount…';
  api('/api/pi-discount-limit').then(data=>{
    if(limitRequest!==discountLimitRequest)return;
    maximumDiscountPercent=data.maximum_percent;showDiscountLimit();
    el('discountValue').oninput();
  }).catch(error=>{if(limitRequest===discountLimitRequest)el('discountLimitHint').textContent='Unable to load the discount limit. '+error.message;});
  const discount=current.order.discount;
  el('discountType').value=discount?.type==='unit_amount'?'amount':discount?.type||'percent';el('discountType').dataset.previous=el('discountType').value;el('discountScope').value=discount?.scope||'all';el('discountMethod').value='individual';
  el('discountValue').value=discount?.value||'';el('discountShow').checked=discount?.show_on_pi??false;el('discountRoundToTen').checked=discount?.round_to_ten??false;
  el('discountSkuChoices').replaceChildren();discountChoices=[];discountPriceInputs=[];discountRowInputs=[];
  const table=document.createElement('table');table.className='discount-price-table';
  table.innerHTML='<thead><tr><th>SKU number</th><th>Original price</th><th>Discount</th><th>Discounted price</th></tr></thead><tbody></tbody>';
  const tbody=table.tBodies[0];
  for(const line of current.lines){
    const row=document.createElement('tr'),skuCell=document.createElement('td'),originalCell=document.createElement('td'),discountCell=document.createElement('td'),targetCell=document.createElement('td');
    const input=document.createElement('input');input.type='checkbox';input.name='discountSku';input.value=String(line.id);input.checked=Boolean(discount?.scope==='all'||discount?.line_ids.includes(line.id));input.onchange=updateDiscountSelection;
    const sku=document.createElement('span');sku.textContent=line.sku;skuCell.append(input,sku);
    const original=Number(line.discount_base_price??line.catalog_original_price??line.unit_price);originalCell.textContent=`${current.order.currency} ${formattedAmount(original)}`;
    const oldPercent=discount?.line_percentages?.[String(line.id)]??(discount?(discount.type==='percent'?Number(discount.value):Number(discount.value)*(discount.type==='unit_amount'?1:1/Number(line.quantity))/original*100):0);
    const target=document.createElement('input');target.type='text';target.inputMode='decimal';target.readOnly=true;target.dataset.lineId=String(line.id);target.dataset.original=String(original);target.value=roundedDiscountPrice(original*(1-Number(oldPercent)/100)).toFixed(2);target.setAttribute('aria-label',`Calculated discounted price for ${line.sku}`);
    const rowDiscount=document.createElement('input');rowDiscount.type='text';rowDiscount.inputMode='decimal';rowDiscount.value=el('discountType').value==='amount'?(original-Number(target.value)).toFixed(2):compactDiscountNumber(oldPercent);rowDiscount.dataset.lineId=String(line.id);rowDiscount.setAttribute('aria-label',`Discount for ${line.sku}`);
    const updatePrice=()=>{const amount=el('discountType').value==='amount',off=rowDiscount.value.trim()===''?0:Number(rowDiscount.value);if(!Number.isFinite(off))return;const pct=amount?(off/original*100):off,price=Math.max(0,original*(1-pct/100));target.value=roundedDiscountPrice(price).toFixed(2);if(maximumDiscountPercent!==null&&pct>Number(maximumDiscountPercent))showDiscountError(`Discount for SKU ${line.sku} must not exceed ${maximumDiscountPercent}%.`);};
    rowDiscount.oninput=()=>{clearDiscountError();updatePrice();};
    discountCell.append(rowDiscount);targetCell.append(target);row.append(skuCell,originalCell,discountCell,targetCell);tbody.append(row);discountChoices.push(input);discountPriceInputs.push(target);discountRowInputs.push(rowDiscount);
  }
  el('discountSkuChoices').append(table);
  discountControls();el('discountError').hidden=true;el('removeDiscount').hidden=!discount;el('discountForm').hidden=false;el('giveDiscount').setAttribute('aria-expanded','true');el('discountValue').focus();
};
el('cancelDiscount').onclick=()=>{el('discountForm').hidden=true;el('giveDiscount').setAttribute('aria-expanded','false');};
async function persistDiscount(remove=false){
  el('applyDiscount').disabled=true;el('removeDiscount').disabled=true;
  try{
    const scope=el('discountScope').value;
    const selected=scope==='all'?discountChoices:discountChoices.filter(input=>input.checked);
    const line_ids=['all','total'].includes(scope)?[]:selected.map(input=>Number(input.value));
    const line_percentages={},line_amounts={};
    let useShared=scope!=='total'&&el('discountMethod').value==='shared'&&selected.every(input=>{const row=discountRowInputs.find(item=>item.dataset.lineId===input.value);return Number(row.value)===Number(el('discountValue').value||0);});
    if(scope!=='total')for(const input of selected){const row=discountRowInputs.find(item=>item.dataset.lineId===input.value),line=current.lines.find(item=>item.id===Number(input.value)),value=Number(row.value);if(!Number.isFinite(value)||value<0)throw new Error(`Enter a valid discount for SKU ${line.sku}.`);if(el('discountType').value==='amount')line_amounts[input.value]=value.toFixed(2);else line_percentages[input.value]=compactDiscountNumber(value);}
    const data={type:scope==='total'?el('discountType').value:el('discountType').value==='amount'?'unit_amount':'percent',value:scope==='total'||useShared?el('discountValue').value:'0',scope,line_ids,show_on_pi:el('discountShow').checked,round_to_ten:el('discountRoundToTen').checked,...(scope==='total'||useShared?{}:el('discountType').value==='amount'?{line_amounts,line_amounts_currency:current.order.currency}:{line_percentages})};
    await api(`/api/orders/${current.order.id}/discount`,remove?{method:'DELETE'}:json('PUT',data));
    await showDetails(current.order.id);message(remove?'Discount removed.':'Discount saved. PI amounts will include this discount.');
  }catch(error){
    if(!remove&&/discount.*(?:limit|exceed)/i.test(error.message)){
      showDiscountError(error.message+' Enter a lower discount and try again.',true);
    }else{el('discountError').textContent=error.message;el('discountError').hidden=false;}
  }
  finally{el('applyDiscount').disabled=false;el('removeDiscount').disabled=false;}
}
el('discountForm').onsubmit=event=>{event.preventDefault();persistDiscount();};
el('removeDiscount').onclick=()=>persistDiscount(true);
function action(label,callback,danger=false){
  const button=document.createElement('button');button.type='button';button.className='btn-sm'+(danger?' btn-del':'');
  const icons={Details:'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',Edit:'m16 3 5 5-12 12-6 1 1-6L16 3Z M13 6l5 5',Delete:'M3 6h18 M9 6V3h6v3 M5 6l1 15h12l1-15 M10 10v7 M14 10v7'};
  if(icons[label]){
    button.className+=' order-action-icon';button.title=label;button.setAttribute('aria-label',label);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    for(const [key,value] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.8','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true',focusable:'false'}))svg.setAttribute(key,value);
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');path.setAttribute('d',icons[label]);svg.append(path);button.append(svg);
  }else button.textContent=label;
  button.onclick=()=>callback().catch(error=>message(error.message,true));return button;
}
function cell(row,value){const td=document.createElement('td');td.textContent=value??'';row.append(td);return td;}
async function deleteOrder(order){
  if(!window.confirm(`Are you sure you want to delete PI ${order.reference}? Its saved invoice, order details and versions will be permanently deleted. The audit event will be retained.`))return;
  await api(`/api/orders/${order.id}`,{method:'DELETE'});
  detailVersion++;formVersion++;current=null;invoicePreview.reset();el('detail').hidden=true;el('editor').hidden=true;
  await load();message(`PI ${order.reference} and its saved records deleted.`);
  if(params.get('embedded')==='1')window.parent.postMessage({type:'amt-order-close'},location.origin);
}
function addressText(address){return addressFields.map(key=>address?.[key]).filter(Boolean).join('\n')||'Not provided';}
function clientAddress(client,kind='shipping'){
  const clientCountry=kind==='shipping'?client?.country:'';
  const location=String(client?.location||'').trim();
  if(location)return window.orderLocations.isCountry(location)?{country:clientCountry||location}:{line1:location,...(clientCountry?{country:clientCountry}:{})};
  const preferred=client?.[kind+'_address']||{};
  const fallback=client?.[kind==='shipping'?'billing_address':'shipping_address']||{};
  const address=preferred.line1?preferred:fallback;
  return clientCountry?{...address,country:clientCountry}:address;
}
function formatPartyBlock(party={},address={}){
  const lines=[party.name,...addressFields.filter(key=>key!=='country').map(key=>address?.[key])].filter(Boolean);
  if(address?.country)lines.push('Country: '+address.country);
  lines.push('Tel/Phone: '+(party.phone||''),'PIC: '+(party.pic||''),'Email: '+(party.email||''));
  if(party.gst_number)lines.push('GST: '+party.gst_number);
  return lines.join('\n');
}
function addConsigneePhone(code='',number=''){
  const row=document.createElement('div');row.className='consignee-phone-row';
  const codeLabel=document.createElement('label');codeLabel.textContent='Country code';
  const codeInput=document.createElement('input');codeInput.type='text';codeInput.maxLength=5;codeInput.placeholder='+31';codeInput.value=code;codeLabel.append(codeInput);
  const numberLabel=document.createElement('label');numberLabel.textContent='Phone number';
  const numberInput=document.createElement('input');numberInput.type='tel';numberInput.placeholder='6 1234 5678';numberInput.value=number;numberLabel.append(numberInput);
  const remove=document.createElement('button');remove.type='button';remove.className='btn-sm';remove.textContent='Remove';remove.setAttribute('aria-label','Remove consignee phone number');
  remove.onclick=()=>{row.remove();syncConsigneeText();};
  el('consigneePhones').append(row);row.append(codeLabel,numberLabel,remove);
  for(const input of [codeInput,numberInput])input.oninput=syncConsigneeText;
}
function setConsigneeContacts(value,extraPhones=[]){
  const lines=value.split('\n');
  const emails=lines.filter(line=>/^\s*E-?mail\s*:/i.test(line)).flatMap(line=>line.replace(/^\s*E-?mail\s*:\s*/i,'').split(/[\n,]+/));
  const phones=[...lines.filter(line=>/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone)\s*:/i.test(line)).flatMap(line=>line.replace(/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone)\s*:\s*/i,'').split(',')),...extraPhones];
  const uniquePhones=[...new Map(phones.map(value=>value.trim()).filter(Boolean).map(value=>{
    const match=value.match(/^(\+[0-9]{1,3})\s*(.*)$/);
    const key=match?match[1].replace(/\D/g,'')+'|'+match[2].replace(/\D/g,''):value.replace(/\D/g,'');
    return [key,value];
  })).values()];
  el('consigneeEmails').value=emails.map(item=>item.trim()).filter(Boolean).join('\n');
  el('consigneePhones').replaceChildren();
  for(const raw of uniquePhones){const number=raw.trim(),match=number.match(/^(\+[0-9]{1,3})\s*(.*)$/);addConsigneePhone(match?.[1]||window.orderLocations.countryCode(el('destination').value),match?match[2]:number);}
  if(!uniquePhones.length)addConsigneePhone(window.orderLocations.countryCode(el('destination').value),'');
}
function syncConsigneeText(){
  const india=el('destination').value.trim().toUpperCase()==='INDIA';
  const details=[
    el('consigneeCountry').value.trim()?`Country: ${el('consigneeCountry').value.trim()}`:'',
    india&&el('consigneeGst').value.trim()?`GST No.: ${el('consigneeGst').value.trim()}`:'',
    el('consigneePic').value.trim()?`PIC: ${el('consigneePic').value.trim()}`:'',
  ].filter(Boolean).join('\n');
  el('consignee_details').value=details;
  const lines=window.orderLocations.joinParty(el('consignee_primary').value,details).split('\n').filter(line=>!/^[\s]*(?:Tel(?:\/Phone)?|Telephone|Phone|E-?mail)\s*:/i.test(line));
  const phones=[...el('consigneePhones').querySelectorAll('.consignee-phone-row')].map(row=>{
    const fields=row.querySelectorAll('input');return [fields[0].value.trim(),fields[1].value.trim()].filter(Boolean).join(' ');
  }).filter(Boolean);
  const emails=el('consigneeEmails').value.split(/[\n,]+/).map(value=>value.trim()).filter(Boolean);
  if(phones.length)lines.push('Tel/Phone: '+phones.join(', '));
  if(emails.length)lines.push('Email: '+emails.join(', '));
  el('consignee_text').value=lines.join('\n');el('consignee_text').oninput();
}
function consigneeContactData(){
  return {
    consignee_address:el('consignee_primary').value.trim(),
    consignee_emails:el('consigneeEmails').value.split(/[\n,]+/).map(value=>value.trim()).filter(Boolean),
    consignee_phones:[...el('consigneePhones').querySelectorAll('.consignee-phone-row')].map(row=>{
      const fields=row.querySelectorAll('input');return [fields[0].value.trim(),fields[1].value.trim()].filter(Boolean).join(' ');
    }).filter(Boolean),
    consignee_gst_number:el('consigneeGst').value.trim(),
    consignee_pic:el('consigneePic').value.trim(),
  };
}
el('addConsigneePhone').onclick=()=>addConsigneePhone();
el('consigneeEmails').oninput=syncConsigneeText;
el('consigneeCountry').oninput=()=>{
  const country=el('consigneeCountry').value.trim().toUpperCase();
  el('consigneeCountry').value=country;el('destination').value=country;
  setIndiaCurrency();el('dispatch_method').value=country==='INDIA'?'local courier':'DHL/Fedex/Aramex';
  syncConsigneeText();
};
el('consigneePic').oninput=syncConsigneeText;
function showPartyFields(prefix){
  if(prefix!=='consignee'){
    if(prefix==='buyer'){
      el('buyerGstField').hidden=el('destination').value.trim().toUpperCase()!=='INDIA'||el('buyer_same').checked;
      el('buyerGst').value=window.orderLocations.gstNumber(el('buyer_text').value);
      el('buyer_primary').value=window.orderLocations.addressOnly(el('buyer_text').value,el('destination').value);
      el('buyerCountry').value=buyerCountryFromText(el('buyer_text').value)||(el('destination').value.trim().toUpperCase()==='INDIA'?'INDIA':'');
    }else{
      el(prefix+'_text').value=window.orderLocations.withGst(el(prefix+'_text').value,'');
      el(prefix+'_primary').value=el(prefix+'_text').value;
    }
    return;
  }
  const [primary,secondary]=window.orderLocations.partyParts(el(prefix+'_text').value,el('destination').value);
  const phoneLines=primary.split('\n').filter(line=>/^\s*\+?[0-9][0-9 ()-]{6,}\s*$/.test(line));
  let addressLines=primary.split('\n').filter(line=>!/^\s*\+?[0-9][0-9 ()-]{6,}\s*$/.test(line));
  if(prefix==='consignee'){
    el('consigneeGst').value=window.orderLocations.gstNumber(el('consignee_text').value)||
      (el('destination').value.trim().toUpperCase()==='INDIA'?window.orderLocations.gstNumber(el('buyer_text').value):'');
    el(prefix+'_details').value=secondary.split('\n').filter(line=>!/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone|E-?mail)\s*:/i.test(line)).join('\n');
    const country=secondary.split('\n').map(line=>line.match(/^\s*Country\s*:\s*(.*)$/i)).find(Boolean)?.[1]?.trim()||secondary.split('\n').map(line=>line.trim()).find(line=>window.orderLocations.isCountry(line))||el('destination').value;
    const pic=secondary.split('\n').map(line=>line.match(/^\s*PIC\s*:\s*(.*)$/i)).find(Boolean)?.[1]?.trim()||'';
    const extraAddress=secondary.split('\n').filter(line=>line.trim()&&!/^\s*(?:Country\s*:|GST(?:IN|\s*(?:No\.?|Number))?\s*:|Tel(?:\/Phone)?\s*:|Telephone\s*:|Phone\s*:|PIC\s*:|E-?mail\s*:)/i.test(line)&&!window.orderLocations.isCountry(line.trim()));
    addressLines=[...addressLines,...extraAddress];
    el('consignee_primary').value=addressLines.join('\n');
    el('consigneeCountry').value=country;el('consigneePic').value=pic;
    setConsigneeContacts(secondary,phoneLines);
    syncConsigneeText();
  }else{el(prefix+'_primary').value=addressLines.join('\n');el(prefix+'_details').value=secondary;}
}
function buyerCountryFromText(value){
  const lines=value.split('\n');
  const explicit=lines.slice(1).map(line=>line.match(/^\s*Country\s*:\s*(.*)$/i)).find(Boolean);
  return explicit?.[1]?.trim()||lines.slice(1).map(line=>line.trim()).find(line=>window.orderLocations.isCountry(line))||'';
}
el('buyerCountry').onchange=()=>{
  const oldCountry=buyerCountryFromText(el('buyer_text').value)||el('destination').value;
  const country=el('buyerCountry').value.trim().toUpperCase();
  el('buyerCountry').value=country;
  const recoded=window.orderLocations.phoneBlockForCountry(el('buyer_text').value,oldCountry,country);
  const lines=recoded.split('\n').filter((line,index)=>!index||(!/^\s*Country\s*:/i.test(line)&&!window.orderLocations.isCountry(line.trim())));
  const contact=lines.findIndex((line,index)=>index>0&&/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone|PIC|E-?mail)\s*:/i.test(line));
  if(country)lines.splice(contact<0?lines.length:contact,0,country);
  el('buyer_text').value=lines.join('\n');
  el('buyer_same').checked=false;
  showPartyFields('buyer');updateComposer();
};
function syncConsignee(){for(const prefix of ['buyer','notify'])if(el(prefix+'_same').checked){el(prefix+'_text').value=window.orderLocations.addressOnly(el('consignee_text').value,el('destination').value);showPartyFields(prefix);}updateComposer();}
for(const prefix of ['consignee','buyer','notify']){
  const changed=()=>{
    if(prefix==='consignee'){syncConsigneeText();return;}
    el(prefix+'_text').value=el(prefix+'_primary').value;
    if(prefix==='buyer'){
      const country=el('buyerCountry').value.trim()||(el('destination').value.trim().toUpperCase()==='INDIA'?'INDIA':'');
      if(country)el(prefix+'_text').value=window.orderLocations.countryBlock(el(prefix+'_text').value,country);
      el(prefix+'_text').value=window.orderLocations.withGst(el(prefix+'_text').value,el('buyerGst').value);
    }
    el(prefix+'_text').oninput();
    if(prefix==='buyer')el('buyerCountry').value=buyerCountryFromText(el('buyer_text').value);
  };
  el(prefix+'_primary').oninput=changed;if(prefix==='consignee')el(prefix+'_details').oninput=changed;
}
function refreshConsigneeGst(){
  const india=el('destination').value.trim().toUpperCase()==='INDIA';
  el('consigneeGstField').hidden=!india;
  el('buyerGstField').hidden=true;
  el('consigneeGst').value=window.orderLocations.gstNumber(el('consignee_text').value)||
    (india?window.orderLocations.gstNumber(el('buyer_text').value):'');
  el('buyerGst').value='';
}
function setIndiaCurrency(){const india=el('destination').value.trim().toUpperCase()==='INDIA';if(india&&el('currency').value!=='INR'){el('currency').value='INR';initialDrafts.currencyChanged();}if(india&&!buyerCountryFromText(el('buyer_text').value)){el('buyerCountry').value='INDIA';}refreshConsigneeGst();}
el('destination').oninput=()=>{
  const country=el('destination').value.trim().toUpperCase();el('consigneeCountry').value=country;
  setIndiaCurrency();el('dispatch_method').value=country==='INDIA'?'Local courier':'DHL/Fedex/Aramex';
  syncConsigneeText();
};
el('destination').onchange=()=>{
  el('destination').value=el('destination').value.trim().toUpperCase();setIndiaCurrency();
  el('dispatch_method').value=el('destination').value==='INDIA'?'local courier':'DHL/Fedex/Aramex';
  el('consignee_text').value=window.orderLocations.countryBlock(el('consignee_text').value,el('destination').value);
  showPartyFields('consignee');
  const primaryPhone=el('consigneePhones').querySelector('.consignee-phone-row input');
  if(primaryPhone)primaryPhone.value=window.orderLocations.countryCode(el('destination').value);
  syncConsigneeText();
  syncConsignee();refreshConsigneeGst();
};
el('consigneeGst').oninput=()=>{
  el('consignee_text').value=window.orderLocations.withGst(el('consignee_text').value,el('consigneeGst').value);
  showPartyFields('consignee');syncConsignee();
};
el('buyerGst').oninput=()=>{el('buyer_text').value=window.orderLocations.withGst(el('buyer_text').value,el('buyerGst').value);showPartyFields('buyer');updateComposer();};
for(const prefix of ['buyer','notify']){
  el(prefix+'_text').oninput=()=>{refreshConsigneeGst();updateComposer();};
  el(prefix+'_same').onchange=()=>{if(el(prefix+'_same').checked)el(prefix+'_text').value=window.orderLocations.addressOnly(el('consignee_text').value,el('destination').value);else if(prefix==='buyer'&&el('destination').value.trim().toUpperCase()==='INDIA')el('buyer_text').value=window.orderLocations.withGst(el('buyer_text').value,window.orderLocations.gstNumber(el('consignee_text').value));showPartyFields(prefix);refreshConsigneeGst();openPartyEditor(prefix,!el(prefix+'_same').checked);updateComposer();if(!el(prefix+'_same').checked)el(prefix+'_primary').focus();};
}
el('consignee_text').oninput=()=>{syncConsignee();refreshConsigneeGst();};
const initialDrafts=window.createSkuDraftEditor(el('initialDrafts'),()=>({client_id:Number(clientScope)}),()=>el('currency').value,null,true);
const lineDrafts=window.createSkuDraftEditor(el('lineDrafts'),()=>({client_id:current.order.client_id}),()=>current.order.currency,async lines=>{
  await api(`/api/orders/${current.order.id}/lines/bulk`,json('POST',{lines}));await showDetails(current.order.id);
},true,()=>current?.lines||[]);
el('currency').onchange=()=>{setIndiaCurrency();initialDrafts.currencyChanged();};


function selectOrderTab(name){
  for(const [key,button]of [['items','tabItems'],['details','tabDetails'],['history','tabHistory']]){
    el(key+'Tab').hidden=key!==name;el(button).setAttribute('aria-selected',String(key===name));el(button).tabIndex=key===name?0:-1;
  }
}
for(const [name,id]of [['items','tabItems'],['details','tabDetails'],['history','tabHistory']]){
  el(id).onclick=()=>selectOrderTab(name);
  el(id).onkeydown=event=>{
    const names=['items','details','history'];const index=names.indexOf(name);
    if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){
      event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?2:(index+(event.key==='ArrowRight'?1:2))%3;
      selectOrderTab(names[next]);el(['tabItems','tabDetails','tabHistory'][next]).focus();
    }
  };
}
function commercialDirty(){return commercialInputs.some(item=>item.hsn.value.trim()!==item.originalHsn||item.condition.value.trim()!==item.originalCondition);}
function updatePiReadiness(){
  if(!current)return;
  const missing=current.lines.filter(line=>!line.hsn_code||!line.item_condition);
  const dirty=commercialDirty(),empty=!current.lines.length,legacy=Boolean(current.legacy_lines_requiring_review?.length);
  el('generatePi').disabled=dirty||savingCommercial;
  el('saveItemDetails').hidden=!current.order.can_edit;el('saveItemDetails').disabled=!dirty||savingCommercial;
  el('completeItemDetails').hidden=!current.order.can_edit||!missing.length;
  el('piReadiness').className='pi-readiness'+(dirty||missing.length||empty||legacy?' needs-attention':' is-ready');
  el('readinessTitle').textContent=dirty?'Save your item changes':empty?'Add items to this order':missing.length?`${missing.length} item${missing.length===1?' needs':'s need'} PI details`:legacy?'Review historical quantities':'Item details are complete';
  el('readinessHint').textContent=dirty?'Save item details below before generating your PI.':empty?'Add at least one SKU before generating a PI.':missing.length?`Optional: complete HSN code and item condition in the highlighted fields (${missing.slice(0,3).map(line=>line.sku).join(', ')}${missing.length>3?' and '+(missing.length-3)+' more':''}).`:legacy?'Historical quantities are available to review below.':'Choose the invoice currency below. Amounts use your saved prices and the configured exchange rates.';
  el('itemDetailsHint').textContent=dirty?'You have unsaved item details.':current.shared_hsn_code?'HSN code is shared across all SKUs and managed by TLs/admins in Configuration. Review each item condition before saving.':'TLs/admins can set a shared HSN code in Configuration. At least one SKU, PI number and purchase order number are required for generation.';
}
el('completeItemDetails').onclick=()=>{
  selectOrderTab('items');const first=commercialInputs.flatMap(item=>[item.hsn,item.condition]).find(input=>!input.value.trim());
  if(first){first.scrollIntoView({behavior:'smooth',block:'center'});first.focus();}
};
el('saveItemDetails').onclick=async()=>{
  if(!commercialDirty())return;savingCommercial=true;updatePiReadiness();
  try{
    const lines=commercialInputs.filter(item=>item.hsn.value.trim()!==item.originalHsn||item.condition.value.trim()!==item.originalCondition).map(item=>({id:item.id,hsn_code:item.hsn.value.trim(),item_condition:item.condition.value.trim()}));
    await api(`/api/orders/${current.order.id}/line-commercial-details`,json('PUT',{lines}));
    await showDetails(current.order.id);message('Item details saved.');
  }catch(error){message(error.message,true);}finally{savingCommercial=false;updatePiReadiness();}
};

async function load() {
  const query=new URLSearchParams({page,page_size:25,q:el('search').value,status:el('filterStatus').value,sort:el('sort').value,direction:el('direction').value});
  if(clientScope)query.set('client_id',clientScope);if(enquiryScope)query.set('enquiry_id',enquiryScope);
  const data=await api('/api/orders?'+query);pages=data.pages;
  if(page>Math.max(1,pages)){page=Math.max(1,pages);return load();}
  el('summary').textContent=`${data.total} matching orders`;
  el('pageInfo').textContent=`Page ${page} of ${Math.max(1,pages)}`;
  el('previous').disabled=page<=1;el('next').disabled=page>=pages;el('orders').replaceChildren();
  data.orders.forEach(order=>{
    const row=document.createElement('tr');
    const reference=cell(row,'');reference.append(action(order.reference,()=>showDetails(order.id)));
    [order.client_name,order.enquiry_reference,order.order_date,order.status,order.currency,order.creator_name].forEach(value=>cell(row,value));
    const actions=cell(row,'');actions.append(action('Details',()=>showDetails(order.id)));
    if(order.can_edit)actions.append(action('Edit',()=>editOrder(order.id)));
    if(order.can_delete_order)actions.append(action('Delete',()=>deleteOrder(order),true));
    el('orders').append(row);
  });
  if(!data.orders.length){const row=document.createElement('tr');const td=cell(row,'No orders match your filters.');td.colSpan=8;el('orders').append(row);}
}

async function prepareClient(clientId,delivery=null,version=formVersion) {
  await window.orderLocations.ready;
  const result=await api(`/api/leads/${clientId}`);if(version!==formVersion)return false;
  clientData=result;const client=result.lead;
  const saved=clientAddress(client);
  if(!delivery)el('destination').value=saved.country||'';
  const contact=client.contact_persons?.[0]||{};
  const base={name:client.company||client.name,email:client.email||client.emails?.[0]||contact.email,
    phone:(client.phone_country_code&&client.phone_number?[client.phone_country_code,client.phone_number].join(' '):client.phone)||client.phones?.[0]||contact.phone,pic:contact.name};
  const defaults=formatPartyBlock(base,saved);
  let consignee=delivery?.consignee_text??(delivery?.consignee?.name?
    formatPartyBlock(delivery.consignee,delivery.shipping_address):defaults);
  if(delivery&&typeof delivery.consignee_address==='string'){
    const [,secondary]=window.orderLocations.partyParts(consignee,el('destination').value);
    consignee=window.orderLocations.joinParty(delivery.consignee_address,secondary);
  }
  const [currentPrimary,currentSecondary]=window.orderLocations.partyParts(consignee,el('destination').value);
  const currentAddressLines=currentPrimary.split('\n').map(line=>line.trim()).filter(Boolean);
  if(currentAddressLines.length<=1){
    const savedShipping=delivery?.shipping_address||{};
    const fallbackAddress=addressFields.filter(key=>key!=='country').map(key=>
      savedShipping[key]||saved[key]||'').filter(Boolean);
    const name=currentAddressLines[0]||delivery?.consignee?.name||client.company||client.name||'';
    if(name||fallbackAddress.length){
      const fallbackPrimary=[name,...fallbackAddress].filter(Boolean).join('\n');
      consignee=window.orderLocations.joinParty(fallbackPrimary,currentSecondary);
    }
  }
  const emails=[client.email,...(client.emails||[]),...(client.contact_persons||[]).map(person=>person.email)].map(value=>String(value||'').trim()).filter(Boolean);
  const primaryCode=client.phone_country_code||'';
  const phones=[primaryCode&&client.phone_number?primaryCode+' '+client.phone_number:client.phone,
    ...(client.phones||[]).map(value=>primaryCode&&!/^\s*\+/.test(value)?primaryCode+' '+value:value),
    ...(client.contact_persons||[]).map(person=>person.phone)].map(value=>String(value||'').trim()).filter(Boolean);
  const unique=(values,key)=>[...new Map(values.map(value=>[key(value),value])).values()];
  const uniqueEmails=unique(emails,value=>value.toLowerCase());
  const uniquePhones=unique(phones,value=>value.replace(/\D/g,''));
  const hasPhone=/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone)\s*:/im.test(consignee);
  const hasEmail=/^\s*E-?mail\s*:/im.test(consignee);
  if(!delivery||(!hasPhone&&uniquePhones.length)||(!hasEmail&&uniqueEmails.length)){
    const lines=consignee.split('\n').filter(line=>{
      if(!delivery)return !/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone|E-?mail)\s*:/i.test(line);
      if(!hasPhone)return !/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone)\s*:/i.test(line);
      if(!hasEmail)return !/^\s*E-?mail\s*:/i.test(line);
      return true;
    });
    if((!delivery||!hasPhone)&&uniquePhones.length)lines.push('Tel/Phone: '+uniquePhones.join(', '));
    if((!delivery||!hasEmail)&&uniqueEmails.length)lines.push('Email: '+uniqueEmails.join(', '));
    consignee=lines.join('\n');
  }
  if(delivery&&(Array.isArray(delivery.consignee_emails)||Array.isArray(delivery.consignee_phones))){
    const lines=consignee.split('\n').filter(line=>!/^[\s]*(?:Tel(?:\/Phone)?|Telephone|Phone|E-?mail|GST(?:IN|\s*(?:No\.?|Number))?|PIC)\s*:/i.test(line));
    if(delivery.consignee_gst_number)lines.push('GST No.: '+delivery.consignee_gst_number);
    if(delivery.consignee_pic)lines.push('PIC: '+delivery.consignee_pic);
    if(delivery.consignee_phones?.length)lines.push('Tel/Phone: '+delivery.consignee_phones.join(', '));
    if(delivery.consignee_emails?.length)lines.push('Email: '+delivery.consignee_emails.join(', '));
    consignee=lines.join('\n');
  }
  consignee=window.orderLocations.phoneBlock(consignee,delivery?el('destination').value:saved.country||'');
  el('consignee_text').value=window.orderLocations.withGst(consignee,window.orderLocations.gstNumber(consignee));
  for(const [prefix,key,party,address]of [
    ['buyer','buyer_text',delivery?.buyer,delivery?.billing_address],
    ['notify','notify_text',delivery?.notify_party,delivery?.notify_party?.address],
  ]){
    let value=delivery?.[key]??(party?.name?formatPartyBlock(party,address):window.orderLocations.addressOnly(consignee,el('destination').value));
    if(value===consignee)value=window.orderLocations.addressOnly(value);
    el(prefix+'_text').value=value;el(prefix+'_same').checked=prefix==='buyer'&&delivery?.buyer_is_separate===true?false:prefix==='buyer'&&delivery?.buyer_is_separate===false?true:prefix==='notify'&&delivery?.notify_is_same===true?true:prefix==='notify'&&delivery?.notify_is_same===false?false:value===window.orderLocations.addressOnly(consignee,el('destination').value);
  }
  for(const prefix of ['consignee','buyer','notify'])showPartyFields(prefix);
  if(!delivery){
    el('buyer_same').checked=true;el('notify_same').checked=true;
    el('buyer_text').value=window.orderLocations.addressOnly(el('consignee_text').value,el('destination').value);
    el('notify_text').value=window.orderLocations.addressOnly(el('consignee_text').value,el('destination').value);
    showPartyFields('buyer');showPartyFields('notify');
    el('dispatch_method').value=el('destination').value.trim().toUpperCase()==='INDIA'?'local courier':'DHL/Fedex/Aramex';
    const primaryPhone=el('consigneePhones').querySelector('.consignee-phone-row input');
    if(primaryPhone)primaryPhone.value=window.orderLocations.countryCode(el('destination').value);
    syncConsigneeText();
  }
  setIndiaCurrency();refreshConsigneeGst();
  return true;
}
async function createOrder() {
  if(!clientScope)throw new Error('Open a client in Clients & PI to add an order.');
  const version=++formVersion;editing=null;el('orderForm').reset();initialDrafts.reset();
  updateOrderStatusUI(null);
  el('initialDrafts').hidden=true;el('initialLines').hidden=false;
  el('formTitle').textContent='New order';el('referenceHint').textContent='Your order reference will be created when you save.';
  const parts=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date()).map(part=>[part.type,part.value]));
  el('order_date').value=`${parts.year}-${parts.month}-${parts.day}`;
  el('shipping_charges').value='0.00';
  el('bank_charges').value='0.00';
  el('delivery_terms').value='DAP';el('delivery_time').value='4 to 6 business days';el('dispatch_method').value='DHL/Fedex/Aramex';
  el('pi_reference').value='';el('pi_reference').readOnly=!canEditPIReference;
  if(!await prepareClient(Number(clientScope),null,version))return;
  if(!clientData.lead.can_edit||!clientData.lead.is_active)throw new Error('Choose an editable, active client.');
  el('editor').hidden=false;el('detail').hidden=true;resetComposer();el('editor').scrollIntoView({behavior:'smooth'});
}
async function editOrder(id) {
  const version=++formVersion;
  const data=await api(`/api/orders/${id}`);if(!data.order.can_edit)throw new Error('Client access is read-only.');
  if((clientScope&&String(data.order.client_id)!==clientScope)||(enquiryScope&&String(data.order.enquiry_id)!==enquiryScope))throw new Error('PI does not belong to the selected record.');
  if(version!==formVersion)return;
  updateOrderStatusUI(data.order);
  editing=id;initialDrafts.reset();el('initialLines').hidden=true;
  headerFields.forEach(key=>{el(key).value=data.order[key];});if(!await prepareClient(data.order.client_id,data.delivery,version))return;
  el('pi_reference').readOnly=!canEditPIReference;
  el('detail').hidden=true;el('formTitle').textContent='Edit PI';el('referenceHint').textContent=data.order.reference;el('editor').hidden=false;resetComposer();el('editor').scrollIntoView({behavior:'smooth'});
}
el('orderForm').onsubmit=async event=>{
  event.preventDefault();
  const invalid=el('orderForm').querySelector?.('input:invalid,textarea:invalid,select:invalid');
  if(invalid){revealInvalidControl(invalid);return;}
  el('save').disabled=true;el('save').textContent='Saving…';el('formError').hidden=true;
  try {
    if(!clientData)throw new Error('Choose a client before saving.');
    el('destination').value=el('destination').value.trim().toUpperCase();setIndiaCurrency();
    el('consigneeCountry').value=el('destination').value;
    if(!el('buyer_same').checked){
      const country=el('buyerCountry').value.trim().toUpperCase();
      const previous=buyerCountryFromText(el('buyer_text').value);
      if(country&&country!==previous){
        el('buyer_text').value=window.orderLocations.countryBlock(el('buyer_text').value,country,[previous]);
      }
    }
    syncConsigneeText();
    el('consignee_text').value=window.orderLocations.countryBlock(el('consignee_text').value,el('destination').value);
    if(el('destination').value==='INDIA'){
      const gst=el('consigneeGst').value.trim()||window.orderLocations.gstNumber(el('buyer_text').value);
      el('consignee_text').value=window.orderLocations.withGst(el('consignee_text').value,gst);
      el('buyer_text').value=window.orderLocations.withGst(el('buyer_text').value,'');
    }else el('consignee_text').value=window.orderLocations.withGst(el('consignee_text').value,window.orderLocations.gstNumber(el('consignee_text').value));
    syncConsignee();
    const data=Object.fromEntries(headerFields.map(key=>[key,el(key).value]));
    data.delivery={consignee_text:el('consignee_text').value,buyer_text:el('buyer_text').value,buyer_is_separate:!el('buyer_same').checked,
      notify_text:el('notify_text').value,notify_is_same:el('notify_same').checked,...consigneeContactData()};
    if(editing===null){data.client_id=Number(clientScope);data.lines=el('initialDrafts').hidden?[]:initialDrafts.values();}
    const result=await api(editing===null?'/api/orders':`/api/orders/${editing}`,json(editing===null?'POST':'PUT',data));
    el('editor').hidden=true;await load();await showDetails(result.order.id);message('PI saved.');
  }catch(error){if(window.skuFeedback){el('formError').hidden=true;}else{el('formError').textContent=error.message;el('formError').hidden=false;el('formError').focus();}message(error.message,true);}finally{el('save').disabled=false;el('save').textContent=editing===null?'Save draft':'Save changes';}
};

async function showDetails(id) {
  const version=++detailVersion;const data=await api(`/api/orders/${id}`);if(version!==detailVersion)return;
  if((clientScope&&String(data.order.client_id)!==clientScope)||(enquiryScope&&String(data.order.enquiry_id)!==enquiryScope))throw new Error('PI does not belong to the selected record.');
  current=data;commercialInputs=[];editingLine=null;el('editor').hidden=true;el('piError').hidden=true;el('lineForm').hidden=true;el('lineDrafts').hidden=true;el('copyPanel').hidden=true;lineDrafts.reset();
  const order=data.order;
  updateOrderStatusUI(order);
  el('discountForm').hidden=true;el('giveDiscount').hidden=!order.can_edit;el('giveDiscount').disabled=!data.lines.length&&!order.discount;el('giveDiscount').setAttribute('aria-expanded','false');
  const discount=order.discount;
  el('giveDiscount').textContent=discount?'Edit discount':'Give discount';
  const target=discount?.scope==='total'?'order total':discount?.scope==='all'?'all SKUs':data.lines.filter(line=>discount?.line_ids.includes(line.id)).map(line=>line.sku).join(', ');
  const rates=discount?.line_percentages?Object.values(discount.line_percentages):[];
  const rateSummary=discount?.line_amounts?`${order.currency} ${Object.values(discount.line_amounts).join(' / ')} per unit`:rates.length?`${new Set(rates).size===1?rates[0]+'%':`up to ${Math.max(...rates.map(Number)).toFixed(2)}%`} per SKU`:`${discount?.type==='percent'?discount.value+'%':order.currency+' '+discount?.value+(discount?.scope==='total'?'':discount?.type==='unit_amount'?' per unit':' per SKU line')}`;
  el('discountSummary').textContent=discount?`Discount: ${rateSummary} on ${target}. ${discount.show_on_pi?'Shown in the PI.':'Hidden in the PI; reduced amounts still apply.'}`:'';
  el('conversionHint').textContent='Choose the currency for this proforma invoice.';
  el('piForm').hidden=!order.can_edit||order.status==='cancelled';el('piCurrency').value='';
  el('bulkDescriptionField').hidden=data.lines.length<=4;
  el('bulkDescription').required=data.lines.length>4;el('bulkDescription').value=DEFAULT_BULK_DESCRIPTION;
  el('invoiceList').replaceChildren();
  invoicePreview.reset();
  for(const invoice of data.invoices||[])appendInvoice(invoice,id);
  if(data.legacy_lines_requiring_review?.length)message('Historical fractional quantities need review before PI generation. Original lines remain preserved in the enquiry history.',true);
  el('legacyReview').replaceChildren();
  for(const source of data.legacy_lines_requiring_review||[]){
    const panel=document.createElement('section');panel.className='order-items';
    const label=document.createElement('p');label.textContent=`Review historical quantity: ${source.sku} / ${source.quantity}. Add a whole-unit replacement line, then explicitly link it here. The original record is preserved.`;panel.append(label);
    if(order.can_edit){
      const select=document.createElement('select');select.setAttribute('aria-label',`Replacement for historical SKU ${source.sku}`);
      select.add(new Option('Choose reviewed replacement line',''));
      for(const line of data.lines)select.add(new Option(`${line.sku} / ${line.quantity}`,line.id));
      const button=action('Confirm reviewed replacement',async()=>{
        await api(`/api/orders/${id}/legacy-lines/${source.id}/review`,json('POST',{replacement_line_id:Number(select.value)}));await showDetails(id);
      });panel.append(select,button);
    }
    el('legacyReview').append(panel);
  }
  el('legacyHistory').hidden=!order.enquiry_id;el('legacyHistory').open=false;el('legacyBody').replaceChildren();
  el('legacyHistory').ontoggle=async()=>{
    if(!el('legacyHistory').open||el('legacyBody').children.length)return;
    try{
      const history=await api(`/api/orders/${id}/legacy-enquiry`);if(version!==detailVersion)return;
      const text=document.createElement('p');text.textContent=`${history.enquiry.reference} / ${history.enquiry.subject} / ${history.enquiry.status}\n${history.enquiry.description}`;el('legacyBody').append(text);
      for(const line of history.lines){const row=document.createElement('p');row.textContent=`${line.sku} / ${line.description} / ${line.quantity} x ${line.currency} ${line.unit_price}${line.is_active?'':' (removed)'}`;el('legacyBody').append(row);}
    }catch(error){message(error.message,true);}
  };
  el('detailTitle').textContent=order.reference;
  el('detailAccess').textContent=`${order.status==='completed'?'Complete':order.status==='draft'?'Pending':order.status} / ${order.currency} / ${order.can_edit?'Editable':'Read only'}`;
  el('editOrder').hidden=!order.can_edit;el('addLine').hidden=!order.can_edit;
  el('deleteOrder').hidden=!order.can_delete_order;
  el('deleteOrder').onclick=()=>deleteOrder(order).catch(error=>message(error.message,true));
  el('recordLinks').replaceChildren();
  for(const [label,url] of [[`Client: ${order.client_name}`,`/clients-orders?client_id=${order.client_id}`]]){const link=document.createElement('a');link.textContent=label;link.href=url;el('recordLinks').append(link);}
  el('detailBody').replaceChildren();
  const section=(label,value)=>{const block=document.createElement('section');const title=document.createElement('h3');title.textContent=label;const text=document.createElement('p');text.textContent=value||'Not provided';block.append(title,text);el('detailBody').append(block);};
  section('PI and PO / PI references',[order.order_date,order.po_reference&&`PO: ${order.po_reference}`,order.pi_reference&&`PI: ${order.pi_reference}`,order.pi_date&&`PI date: ${order.pi_date}`].filter(Boolean).join('\n'));
  section('Payment and delivery terms',[order.payment_terms,order.delivery_terms,order.delivery_time,order.dispatch_method].filter(Boolean).join('\n'));
  el('ownershipHistory').textContent=`Client owner: ${order.owner_name} / PI created by ${order.creator_name} / ${new Date(order.created_at).toLocaleString()}`;
  section('Destination / charges',[order.destination,`Shipping: ${order.currency} ${order.shipping_charges}`,`Bank: ${order.currency} ${order.bank_charges}`].filter(Boolean).join(' / '));
  const destination=data.delivery||{};
  section('Consignee',destination.consignee_text??formatPartyBlock(destination.consignee,destination.shipping_address));
  section('Buyer Details',destination.buyer_text??(destination.buyer?.name?formatPartyBlock(destination.buyer,destination.billing_address):'Same as consignee'));
  section('Notify Details',destination.notify_text??(destination.notify_party?.name?formatPartyBlock(destination.notify_party,destination.notify_party?.address):'Same as consignee'));
  el('lineRows').replaceChildren();
  data.lines.forEach(line=>{
    const row=document.createElement('tr');
    const product=cell(row,'');product.setAttribute('data-label','Item');const sku=document.createElement('strong');sku.className='order-item-sku';sku.textContent=line.sku;
    const description=document.createElement('span');description.className='item-description';description.textContent=line.description;product.append(sku,description);
    if(line.source_enquiry_line_id){const source=document.createElement('small');source.textContent=`Imported enquiry item #${line.source_enquiry_line_id}`;product.append(source);}
    const quantity=cell(row,'');quantity.setAttribute('data-label','Quantity');
    const badge=document.createElement('span');badge.className='order-item-quantity';badge.textContent=line.quantity+' '+(line.uom||'PCs');quantity.append(badge);
    const lineDiscount=order.discount;
    const discountApplies=lineDiscount&&(lineDiscount.scope==='all'||lineDiscount.scope==='total'||lineDiscount.line_ids?.includes(line.id));
    const discountBase=discountApplies&&line.catalog_original_price!=null;
    const shownUnitPrice=discountBase?line.catalog_original_price:line.unit_price;
    const shownAmount=discountBase?(Math.round(Number(line.catalog_original_price)*Number(line.quantity)*100)/100):Number(line.line_total);
    for(const [label,value,secondary]of [
      ['Unit price',shownUnitPrice,discountBase&&Number(line.catalog_sale_price??line.unit_price)!==Number(line.catalog_original_price)?`Agreed price: ${line.currency} ${formattedAmount(line.catalog_sale_price??line.unit_price)}`:''],
      ['Amount',shownAmount,discountBase&&Number(line.catalog_sale_price??line.unit_price)!==Number(line.catalog_original_price)?`Agreed amount: ${line.currency} ${formattedAmount(Number(line.catalog_sale_price??line.unit_price)*Number(line.quantity))}`:'']]){
      const td=cell(row,'');td.setAttribute('data-label',label);td.className='order-item-money';
      const code=document.createElement('span');code.className='order-item-currency';code.textContent=line.currency+' ';
      const number=document.createElement('strong');number.textContent=formattedAmount(value);td.append(code,number);
      if(secondary){const note=document.createElement('small');note.textContent=secondary;td.append(note);}
    }
    const inputs={id:line.id,originalHsn:line.hsn_code||'',originalCondition:line.item_condition||''};
    for(const [key,label,limit,slot]of [['hsn_code','HSN code',20,'hsn'],['item_condition','Item condition',100,'condition']]){
      const td=cell(row,'');td.setAttribute('data-label',label);
      if(order.can_edit){
        const input=document.createElement(key==='item_condition'?'select':'input');
        if(key==='item_condition'){
          const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='Choose item condition';input.append(placeholder);
          for(const condition of ['Used / Second Hand','New / Surplus','Refurbished','For part']){const option=document.createElement('option');option.value=condition;option.textContent=condition;input.append(option);}
        }else{input.type='text';input.maxLength=limit;}
        input.value=line[key]||'';
        input.placeholder=label==='HSN code'?'Enter HSN code':'Choose item condition';input.className='commercial-input';
        input.setAttribute('aria-label',`${label} for ${line.sku}`);input.setAttribute('aria-invalid',String(!input.value));
        if(key==='hsn_code'&&current.shared_hsn_code){input.readOnly=true;input.title='Shared HSN code managed in Configuration';}
        if(key==='hsn_code'&&!line.manual_entry&&!canEditPIReference){input.readOnly=true;input.title='Catalog SKU HSN details are managed by authorized users';}
        input.oninput=input.onchange=()=>{input.setAttribute('aria-invalid',String(!input.value.trim()));updatePiReadiness();};
        td.append(input);inputs[slot]=input;
      }else{td.textContent=line[key]||'Not set';}
    }
    if(order.can_edit&&inputs.hsn&&inputs.condition)commercialInputs.push(inputs);
    const actions=cell(row,'');actions.className='order-item-row-actions';actions.setAttribute('data-label','Actions');
    if(order.can_edit)actions.append(action('Edit',async()=>{if(commercialDirty())throw new Error('Save item details before opening the full line editor.');const latest=(await api(`/api/orders/${id}/lines/${line.id}`)).line;if(!latest.is_active)throw new Error('This line was removed.');editingLine=line.id;editingCatalogLocked=!latest.manual_entry&&!canEditPIReference;for(const [key,value] of Object.entries({lineSku:latest.sku,lineDescription:latest.description,lineQuantity:latest.quantity,linePrice:latest.unit_price,lineCurrency:latest.currency,lineHsn:current.shared_hsn_code||latest.hsn_code||'',lineCondition:latest.item_condition||'',lineUom:latest.uom||'PCs'}))el(key).value=value;for(const key of ['lineSku','lineDescription','lineQuantity','linePrice','lineCurrency','lineHsn','lineCondition','lineUom']){const control=el(key);const locked=key==='lineCondition'?false:key!=='lineUom'&&key!=='lineDescription'&&!latest.manual_entry&&!canEditPIReference;if(control.tagName==='SELECT')control.disabled=locked;else control.readOnly=locked;}el('lineHsn').readOnly=Boolean(current.shared_hsn_code)||(!latest.manual_entry&&!canEditPIReference);el('lineForm').hidden=false;el('lineForm').scrollIntoView({behavior:'smooth'});}));
    if(order.can_delete_line)actions.append(action('Delete',async()=>{if(!window.confirm(`Delete SKU ${line.sku}? History will be retained.`))return;await api(`/api/orders/${id}/lines/${line.id}`,{method:'DELETE'});await showDetails(id);},true));
    el('lineRows').append(row);
  });
  if(!data.lines.length){const row=document.createElement('tr');cell(row,'No active order items.').colSpan=7;el('lineRows').append(row);}
  el('totals').replaceChildren();Object.entries(data.subtotals).forEach(([code,total])=>{
    const card=document.createElement('div');card.className='order-subtotal-card';
    const label=document.createElement('span');label.textContent=order.discount?'Subtotal before discount':'Goods subtotal';
    const amount=document.createElement('strong');amount.textContent=`${code} ${formattedAmount(total)}`;
    card.append(label,amount);el('totals').append(card);
  });
  el('deliveryHistory').replaceChildren();data.delivery_history.forEach(item=>{const p=document.createElement('p');p.textContent=`${new Date(item.recorded_at).toLocaleString()} / version ${item.id}\nShipping: ${addressText(item.shipping_address)}\nBilling: ${addressText(item.billing_address)}`;el('deliveryHistory').append(p);});
  el('revisions').replaceChildren();data.revisions.forEach(item=>{const p=document.createElement('p');p.textContent=`${new Date(item.created_at).toLocaleString()} / ${item.action.replaceAll('_',' ')} / actor #${item.actor_user_id}`;el('revisions').append(p);});
  selectOrderTab('items');updatePiReadiness();
  el('detail').hidden=false;el('detail').scrollIntoView({behavior:'smooth'});
}
el('lineForm').onsubmit=async event=>{event.preventDefault();const button=el('lineForm').querySelector?.('button[type="submit"]');if(button?.disabled)return;if(button)button.disabled=true;try{await api(`/api/orders/${current.order.id}/lines/${editingLine}`,json('PUT',editingCatalogLocked?{description:el('lineDescription').value,quantity:el('lineQuantity').value,uom:el('lineUom').value}:{sku:el('lineSku').value,description:el('lineDescription').value,quantity:el('lineQuantity').value,unit_price:el('linePrice').value,currency:el('lineCurrency').value,hsn_code:el('lineHsn').value,item_condition:el('lineCondition').value,uom:el('lineUom').value}));await showDetails(current.order.id);message('PI line saved.');}catch(error){message(error.message,true);}finally{if(button)button.disabled=false;}};
el('addLine').onclick=()=>{lineDrafts.reset();el('lineDrafts').hidden=!el('lineDrafts').hidden;};
el('cancelLine').onclick=()=>{el('lineForm').hidden=true;};
el('manualToggle').onclick=()=>{el('initialDrafts').hidden=false;el('manualToggle').hidden=true;};

el('newOrder').onclick=()=>createOrder().catch(error=>message(error.message,true));
el('editOrder').onclick=()=>editOrder(current.order.id).catch(error=>message(error.message,true));
el('cancel').onclick=()=>{formVersion++;el('editor').hidden=true;if(params.get('embedded')==='1')window.parent.postMessage({type:'amt-order-close'},location.origin);};el('closeDetail').onclick=()=>{detailVersion++;el('detail').hidden=true;};
el('refresh').onclick=()=>load().catch(error=>message(error.message,true));
el('filters').onsubmit=event=>{event.preventDefault();page=1;load().catch(error=>message(error.message,true));};
el('previous').onclick=()=>{if(page>1){page--;load().catch(error=>message(error.message,true));}};
el('next').onclick=()=>{if(page<pages){page++;load().catch(error=>message(error.message,true));}};
el('piCurrency').onchange=()=>{
  const currency=el('piCurrency').value;
  const convert=Boolean(currency)&&[current.order.currency,...current.lines.map(line=>line.currency)].some(code=>code!==currency);
  el('conversionHint').textContent=convert?'The latest available reference rates in Configuration will be applied automatically.':'Amounts already in the selected currency use their saved prices.';
};
function appendInvoice(invoice,id){
  const existing=invoice.id==null?null:[...el('invoiceList').children].find(item=>item.dataset.invoiceId===String(invoice.id));
  const createdAt=invoice.created_at||existing?.dataset.createdAt||'';
  const row=document.createElement('div');row.className='pi-download-row';
  if(invoice.id!=null)row.dataset.invoiceId=String(invoice.id);
  row.dataset.createdAt=createdAt;
  const title=document.createElement('strong');title.textContent=`${invoice.reference} / ${invoice.currency} / ${createdAt.slice(0,10)}`;row.append(title);
  for(const format of [invoice.workbook_format||'xlsm',...(invoice.has_pdf?['pdf']:[])]){const link=document.createElement('a');link.textContent='Download '+format.toUpperCase();link.href=`/api/orders/${id}/invoices/${invoice.id}/download?format=${format}`;link.onclick=async event=>{event.preventDefault();try{await window.downloadPiFile(link.href);}catch(error){message(error.message,true);}};row.append(link);}
  const versions=[...(invoice.versions||[])].sort((a,b)=>a.version_no-b.version_no);
  if(versions.length){
    const history=document.createElement('div');history.className='pi-version-history';history.setAttribute('aria-label','PI generation history');
    const heading=document.createElement('strong');heading.textContent='Generation history';history.append(heading);
    versions.forEach((version,index)=>{
      const entry=document.createElement('div');entry.className='pi-version-entry';
      const latest=index===versions.length-1;
      const stamp=new Date(version.created_at).toLocaleString();
      const label=document.createElement('span');label.textContent=`Sr. No. ${version.version_no} · Version ${version.version_no} · ${stamp}${latest?' · Latest':''}`;entry.append(label);
      if(version.version_id!=null){
        for(const format of [version.workbook_format||'xlsx',...(version.has_pdf?['pdf']:[])]){
          const link=document.createElement('a');link.textContent=format.toUpperCase();
          link.href=`/api/orders/${id}/invoices/${invoice.id}/versions/${version.version_no}/download?format=${format}`;
          link.onclick=async event=>{event.preventDefault();try{await window.downloadPiFile(link.href);}catch(error){message(error.message,true);}};
          entry.append(link);
        }
      }
      history.append(entry);
    });
    row.append(history);
  }
  if(current?.order.can_edit){
    const edit=document.createElement('button');edit.type='button';edit.className='pi-action-button pi-edit-button';edit.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m16.5 3.5 4 4L8 20H4v-4L16.5 3.5Z"/><path d="m14 6 4 4"/></svg>';edit.title='Edit PI';edit.setAttribute('aria-label','Edit PI '+invoice.reference);
    edit.onclick=async()=>{edit.disabled=true;try{const base=`/api/orders/${id}/invoices/preview`;const result=await api(`/api/orders/${id}/invoices/${invoice.id}/edit-preview`,json('POST',{}));invoicePreview.open(result,base);}catch(error){message(error.message,true);}finally{edit.disabled=false;}};
    row.append(edit);
  }
  if(current?.order.can_edit&&current.order.can_delete_order){
    const remove=document.createElement('button');remove.type='button';remove.className='pi-action-button pi-remove-button';remove.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="m9 7 1-3h4l1 3M6 7l1 14h10l1-14"/></svg>';remove.title='Delete PI';remove.setAttribute('aria-label','Delete PI '+invoice.reference);
    remove.onclick=async()=>{
      if(!window.confirm(`Delete PI ${invoice.reference} from the invoice records?`))return;
      remove.disabled=true;
      try{
        await api(`/api/orders/${id}/invoices/${invoice.id}`,{method:'DELETE'});
        row.remove();if(current?.order.id===id)current.invoices=(current.invoices||[]).filter(item=>item.id!==invoice.id);
        invoicePreview.removeIssued?.(invoice.id);
        message('PI deleted.');
      }catch(error){remove.disabled=false;message(error.message,true);}
    };
    row.append(remove);
  }
  if(existing)existing.replaceWith(row);else el('invoiceList').append(row);
}
const invoicePreview=window.createPiPreview(el('piPreview'),api,json,async result=>{
  appendInvoice({...result,currency:el('piCurrency').value,workbook_format:'xlsx',has_pdf:true},current.order.id);
  current.order.pi_reference=result.reference;el('pi_reference').value=result.reference;
  current.order.status=result.order_status||'completed';updateOrderStatusUI(current.order);
  el('detailAccess').textContent=`${current.order.status==='completed'?'Complete':'Pending'} / ${current.order.currency} / Editable`;
  await load();message(`PI ${result.reference} generated. ${current.order.status==='completed'?'PI marked complete.':'PI remains pending.'} Excel and PDF are ready.`);
},doc=>{
  if(!doc.reference_pending){
    if(current)current.order.pi_reference=doc.reference;
    el('pi_reference').value=doc.reference;
  }
  if(doc.pi_format==='bulk')el('bulkDescription').value=doc.bulk_description;
},async()=>{
  if(current)await showDetails(current.order.id);
});
el('piForm').onsubmit=async event=>{
  event.preventDefault();
  if(!current.lines.length){const error='Add at least one SKU to this order before generating a PI.';el('piError').textContent=error;el('piError').hidden=false;el('piError').focus();message(error,true);return;}
  if(commercialDirty()){updatePiReadiness();el('completeItemDetails').onclick();return;}
  el('piError').hidden=true;el('generatePi').disabled=true;
  try{
    const data={currency:el('piCurrency').value,resume:true};
    if(current.lines.length>4)data.bulk_description=el('bulkDescription').value;
    const base=`/api/orders/${current.order.id}/invoices/preview`;
    const result=await api(base,json('POST',data));
    invoicePreview.open(result,base);
  }catch(error){
    if(error.details?.code==='pi_lines_incomplete')await showDetails(current.order.id);
    el('piError').textContent=error.message;el('piError').hidden=false;message(error.message,true);
  }finally{updatePiReadiness();}
};
(async()=>{try{
  const me=await api('/api/me');canEditPIReference=['admin','manager','sales_tl'].includes(me.role);window.canEditCatalogSku=canEditPIReference;
  if(enquiryScope){const e=(await api(`/api/enquiries/${enquiryScope}`)).enquiry;el('context').textContent=`PI for ${e.reference} / ${e.client_name}`;el('newOrder').hidden=!e.can_edit||!e.client_active;}
  else if(clientScope){const c=(await api(`/api/leads/${clientScope}`)).lead;el('context').textContent=`PI for ${c.name}`;el('newOrder').hidden=!c.can_edit||!c.is_active;}
  if(!clientScope)el('newOrder').hidden=true;
  await load();if(params.get('order_id')){if(params.get('edit')==='1')await editOrder(Number(params.get('order_id')));else await showDetails(Number(params.get('order_id')));}if(params.get('new')==='1')await createOrder();
}catch(error){message(error.message,true);}})();
