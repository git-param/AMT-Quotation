/* Separate party inputs must still save one compatible party block. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');

class Element {
  constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.style={};this.attributes={};this.classList={add(){},remove(){},toggle(){}};}
  append(...items){for(const item of items){if(item.parentElement){const siblings=item.parentElement.children;const index=siblings.indexOf(item);if(index>=0)siblings.splice(index,1);}item.parentElement=this;this.children.push(item);}}
  replaceChildren(...items){this.children=items;}
  replaceWith(item){const parent=this.parentElement;const index=parent.children.indexOf(this);parent.children.splice(index,1,item);item.parentElement=parent;}
  addEventListener(event,handler){this["on"+event]=handler;}
  get firstChild(){return this.children[0];}
  get lastChild(){return this.children.at(-1);}
  setAttribute(key,value){this.attributes[key]=value;}
  querySelectorAll(tag){return this.children.flatMap(child=>[...(child.tag===tag?[child]:[]),...child.querySelectorAll(tag)]);}
  scrollIntoView(){}
  focus(){}
}

test('party and order edits submit only changed fields',async()=>{
  const host=new Element('section'),requests=[];
  const state={preview_id:'preview',document:{date:'2026-10-15',currency:'USD',
    order:{destination:'USA'},delivery:{},assets:{},totals:{shipping:'0.00',lines:[]}},layout:{widths:[1],sections:[
      {name:'header',rows:[[{span:1,style:'',field:'order.destination',value:'USA',label:'Destination'}]]},
      {name:'parties',rows:[[
        {span:1,style:'',party:true,field:'delivery.consignee_text',value:'Company\nStreet\nUSA\nTel/Phone: +12025550123'},
        {span:1,style:'',party:true,field:'delivery.buyer_text',value:'Buyer\nMarket Street\nCANADA'}
      ]]}
    ]}};
  const context={window:{},document:{createElement:tag=>new Element(tag),createTextNode:text=>Object.assign(new Element('#text'),{textContent:text}),getElementById:()=>null},Date,
    fetch:async()=>({ok:true,json:async()=>['USA','CANADA','INDIA']})};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/common/order-locations.js'),'utf8'),context);
  await context.window.orderLocations.ready;
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/orders/pi-preview.js'),'utf8'),context);
  const preview=context.window.createPiPreview(host,async(url,options)=>{
    requests.push(JSON.parse(options.body));return state;
  },(method,data)=>({method,body:JSON.stringify(data)}),async()=>{});
  preview.open(state,'/api/preview');
  let [primary,details,buyer]=host.querySelectorAll('textarea');
  primary.value='Company\nNew Street';primary.oninput();
  await host.querySelectorAll('button').find(button=>button.textContent==='Update preview').onclick();
  assert.deepEqual(requests[0],{delivery:{consignee_text:'Company\nNew Street\nUSA\nTel/Phone: +12025550123'}});
  [primary,details,buyer]=host.querySelectorAll('textarea');
  details.value='USA\nTel/Phone: +12025550199';details.oninput();
  buyer.value='Buyer\nNew Market Street\nCANADA';buyer.oninput();
  const destination=host.querySelectorAll('input').find(input=>input.dataset.piField==='order.destination');
  destination.value='INDIA';destination.oninput();
  await host.querySelectorAll('button').find(button=>button.textContent==='Update preview').onclick();
  assert.deepEqual(requests[1],{delivery:{consignee_text:'Company\nStreet\nUSA\nTel/Phone: +12025550199',
    buyer_text:'Buyer\nNew Market Street\nCANADA'},order:{destination:'INDIA'}});
  await host.querySelectorAll('button').find(button=>button.textContent==='Update preview').onclick();
  assert.deepEqual(requests[2],{});
});

test('PI numeric edits refresh displayed totals and UOM uses fixed choices',async()=>{
  const host=new Element('section');let pending;
  const line={id:1,sku:'PART',description:'Part',quantity:'2',unit_price:'10.00',line_total:'20.00',hsn_code:'85371090',item_condition:'Used',uom:'PCs'};
  const state={preview_id:'p',pdf_url:'/p.pdf',document:{date:'2026-10-15',currency:'INR',prepared_phone:'',order:{destination:'INDIA'},delivery:{},assets:{},
    totals:{lines:[line],shipping:'0.00',subtotal:'20.00',tax:'3.60',grand_total:'23.60',amount_in_words:'Twenty three'}},layout:{widths:[1],sections:[{name:'items',rows:[[{span:1,style:'head',text:'Rate / PCs',rate_heading:true}],[
      {span:1,style:'center',field:'lines.0.quantity',label:'Quantity',value:'2',type:'number',uom:'PCs',uom_field:'lines.0.uom'},
      {span:1,style:'amount',field:'lines.0.unit_price',value:'10.00',type:'number'},
      {span:1,style:'amount',field:'lines.0.line_total',value:'20.00',type:'number',calculated:'lines.0.line_total'},
      {span:1,style:'amount',text:'20.00',calculated:'subtotal'},
      {span:1,style:'bold_amount',text:'23.60',calculated:'grand_total'}
    ]]}]}};
  const context={window:{},document:{createElement:tag=>new Element(tag)},Date,
    setTimeout:callback=>{pending=callback;return 1;},clearTimeout(){}};
  vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/orders/pi-preview.js'),'utf8'),context);
  const preview=context.window.createPiPreview(host,async(url,options)=>{
    assert.equal(url,'/preview/p/calculate');const body=JSON.parse(options.body);
    assert.equal(body.lines[0].unit_price,'25.00');assert.equal(body.lines[0].quantity,'2');
    return {totals:{...state.document.totals,lines:[{...line,unit_price:'25.00',line_total:'50.00'}],subtotal:'50.00',tax:'9.00',grand_total:'59.00'}};
  },(method,data)=>({method,body:JSON.stringify(data)}),async()=>{});
  preview.open(state,'/preview');
  const uom=host.querySelectorAll('select')[0];assert.deepEqual(uom.children.map(option=>option.value),['PCs','Lot','Kit','set']);
  uom.value='Lot';uom.oninput();
  assert.ok(host.querySelectorAll('div').some(node=>node.textContent==='Rate / Lot'));
  uom.value='set';uom.oninput();
  assert.ok(host.querySelectorAll('div').some(node=>node.textContent==='Rate / Set'));
  const price=host.querySelectorAll('input').find(input=>input.dataset.piField==='lines.0.unit_price');
  price.value='25.00';price.oninput();await pending();
  const total=host.querySelectorAll('input').find(input=>input.dataset.piField==='lines.0.line_total');assert.equal(total.value,'50.00');
  assert.ok(host.querySelectorAll('div').some(node=>node.textContent==='₹ 59.00'));
});

test('bulk PI summary and annexure remain independently editable in save and print',async()=>{
  const host=new Element('section'),requests=[],printed=[];
  const lines=Array.from({length:5},(_,index)=>({id:index+1,sku:'PART-'+index,description:'Product '+index,hsn_code:'85371090',item_condition:'New',uom:'PCs',quantity:'1',unit_price:'10.00',line_total:'10.00'}));
  const state={preview_id:'bulk',document:{pi_format:'bulk',bulk_description:'Original cover description',date:'2026-10-16',currency:'USD',order:{},delivery:{},assets:{},totals:{shipping:'0',lines}},layout:{widths:[1],shipping_notice:'Confirm shipment details',sections:[
    {name:'items',rows:[[{span:1,style:'',field:'bulk_description',value:'Original cover description',multiline:true,aria:'First-page description'}]]},
    {name:'annexure',annexure:true,rows:[[{span:1,style:'',field:'lines.4.description',value:'Product 4',multiline:true},
      {span:1,style:'center',field:'lines.4.quantity',value:'1',type:'number',uom:'PCs'},
      {span:1,style:'bold_center',field:'annexure_quantity',value:'5PCs',calculated:'annexure_quantity',auto_quantity:true}]]}
  ]}};
  const context={window:{},document:{createElement:tag=>new Element(tag)},Date,URL:{createObjectURL:()=> 'blob:bulk',revokeObjectURL(){}},fetch:async(url,options)=>{printed.push(JSON.parse(options.body));return {ok:true,blob:async()=>({})};}};
  vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/orders/pi-preview.js'),'utf8'),context);
  const preview=context.window.createPiPreview(host,async(url,options)=>{requests.push(JSON.parse(options.body));state.document.bulk_description=requests.at(-1).bulk_description;return state;},(method,data)=>({method,body:JSON.stringify(data)}),async()=>{});
  preview.open(state,'/bulk-preview');
  const notices=host.querySelectorAll('div').filter(item=>item.className==='pi-shipping-notice');
  assert.equal(notices.length,1);
  assert.equal(notices[0].parentElement.parentElement.className,'pi-paper');
  let cover=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='bulk_description');
  let product=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='lines.4.description');
  const totalQuantity=host.querySelectorAll('input').find(input=>input.dataset.piField==='annexure_quantity');
  totalQuantity.value='1 Lot';totalQuantity.oninput();
  cover.value='Edited cover summary';cover.oninput();product.value='Edited fifth product';product.oninput();
  await host.querySelectorAll('button').find(button=>button.textContent==='Update preview').onclick();
  assert.equal(requests[0].bulk_description,'Edited cover summary');assert.equal(requests[0].lines[4].description,'Edited fifth product');assert.equal(requests[0].lines.length,5);
  assert.equal(requests[0].annexure_quantity,'1 Lot');
  assert.ok(host.querySelectorAll('span').some(node=>node.textContent==='PCs'));
  cover=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='bulk_description');cover.value='Unsaved print description';cover.oninput();
  await host.querySelectorAll('button').find(button=>button.textContent==='PDF print preview').onclick();
  assert.equal(printed[0].bulk_description,'Unsaved print description');
  assert.ok(host.querySelectorAll('div').some(node=>node.className==='pi-annexure-page'));
  state.layout.shipping_notice='';
  preview.open(state,'/bulk-preview');
  assert.equal(host.querySelectorAll('div').filter(item=>item.className==='pi-shipping-notice').length,0);
  const css=fs.readFileSync(path.join(__dirname,'../frontend/orders/orders.css'),'utf8');
  assert.match(css,/\.pi-shipping-notice\{[^}]*font-family:Cambria[^}]*font-size:11pt[^}]*font-weight:700/);
});


test('India GST moves between buyer and consignee and required clears on entry',async()=>{
  const host=new Element('section'),requests=[];
  const state={preview_id:'gst',document:{date:'2026-10-15',currency:'INR',
    order:{destination:'INDIA'},delivery:{buyer_is_separate:false},assets:{},
    totals:{shipping:'0',lines:[]}},layout:{widths:[1],sections:[
      {name:'header',rows:[[{span:1,style:'',field:'order.destination',value:'INDIA'}]]},
      {name:'parties',rows:[[
        {span:1,style:'',party:true,field:'delivery.consignee_text',value:'Consignee Ltd\n12 Harbour Road\nINDIA\nGST No.: *required'},
        {span:1,style:'',party:true,field:'delivery.buyer_text',value:'Buyer Ltd\n12 Harbour Road'}
      ]]}
    ]}};
  const context={window:{},document:{createElement:tag=>new Element(tag),createTextNode:text=>Object.assign(new Element('#text'),{textContent:text}),
    getElementById:()=>null},Date,fetch:async()=>({ok:true,json:async()=>['INDIA','USA']})};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/common/order-locations.js'),'utf8'),context);
  await context.window.orderLocations.ready;
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/orders/pi-preview.js'),'utf8'),context);
  const preview=context.window.createPiPreview(host,async(url,options)=>{
    requests.push(JSON.parse(options.body));return state;
  },(method,data)=>({method,body:JSON.stringify(data)}),async()=>{});
  preview.open(state,'/preview');
  const gst=host.querySelectorAll('input').find(input=>input.attributes['aria-label']==='GST No.');
  const wrap=gst.parentElement;
  const indicator=host.querySelectorAll('span').find(item=>item.textContent==='*Required');
  const buyer=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='delivery.buyer_text');
  const consignee=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='delivery.consignee_text');
  const groupOf=input=>{while(input&&input.className!=='pi-party-editor')input=input.parentElement;return input;};
  assert.ok(wrap.parentElement===groupOf(consignee),'matching addresses keep GST with consignee');
  assert.equal(indicator.hidden,false);
  buyer.value='Buyer Ltd\n34 Market Street';buyer.oninput();
  assert.ok(wrap.parentElement===groupOf(buyer),'different addresses move GST to buyer');
  assert.equal(indicator.hidden,false);
  gst.value='27ABCDE1234F1Z5';gst.oninput();
  assert.equal(indicator.hidden,true);
  buyer.value='Buyer Ltd\n12 Harbour Road';buyer.oninput();
  assert.ok(wrap.parentElement===groupOf(consignee),'matching addresses restore GST placement');
  gst.value='';gst.oninput();
  assert.equal(indicator.hidden,false);
  gst.value='27ABCDE1234F1Z5';gst.oninput();
  await host.querySelectorAll('button').find(button=>button.textContent==='Update preview').onclick();
  assert.match(requests[0].delivery.consignee_text,/GST No.: 27ABCDE1234F1Z5/);
  state.document.delivery.buyer_is_separate=true;
  preview.open(state,'/preview');
  const separateGst=host.querySelectorAll('input').find(input=>input.attributes['aria-label']==='GST No.');
  const separateBuyer=host.querySelectorAll('textarea').find(input=>input.dataset.piField==='delivery.buyer_text');
  assert.ok(separateGst.parentElement.parentElement===groupOf(separateBuyer),'separate buyer keeps GST in buyer section even with a copied address');

});
