/* Editable commercial snapshot; the server owns identity, bank details and totals. */
window.createPiPreview = function (host, api, json, onIssued, onSaved = () => {}, onClosed = () => {}) {
  let state = null,
    issued = null,
    busy = false,
    inputs = [],
    paper,
    printFrame,
    status,
    toolbar;
  let printUrl=null;
  let calculationTimer=null,calculationVersion=0,calculated=[];
  let rateHeaders=[];
  let lineDisplays=[];
  let savedValues=new Map();
  // Amounts on the page stay greyed out until the server confirms them, so an
  // old total is never mistaken for the total of the current quantity.
  // Discounted rates carry 8 decimals; drop only the trailing zeros (90.00000000 -> 90.00).
  const shownRate=value=>String(value).replace(/(\.\d{2}\d*?)0+$/,'$1');
  function setTotalsPending(pending){paper.classList.toggle('pi-totals-pending',pending);}
  let gstEditor=null;
  function updateRateHeading(){
    const units=new Set(state.document.totals.lines.map((line,index)=>{
      const value=inputs.find(item=>item.path===`lines.${index}.uom`)?.input.value||line.uom||'PCs';
      return value.toLowerCase()==='set'?'Set':value;
    }));
    const heading=state.document.pi_format==='bulk'?'Rate / Lot':units.size<=1?'Rate / '+([...units][0]||'PCs'):units.has('PCs')?'Rate / PCs\nor\nRate / Lot':'Rate / Lot';
    rateHeaders.forEach(header=>{header.textContent=heading;});
  }
  function scheduleCalculation(){
    if(calculationTimer)clearTimeout(calculationTimer);
    const version=++calculationVersion;
    setTotalsPending(true);
    calculationTimer=setTimeout(async()=>{
      try{
        const data=collect();
        const result=await api(state.base+'/'+state.preview_id+'/calculate',json('POST',{lines:data.lines,shipping_charges:data.shipping_charges,bank_charges:data.bank_charges}));
        if(version!==calculationVersion||issued)return;
        state.document.totals=result.totals;
        // Discounted rates and notes are derived from quantity by the server.
        for(const display of lineDisplays){
          const line=result.totals.lines[display.index];
          if(!line)continue;
          if(display.rate)display.rate.value=shownRate(line.net_unit_price||line.unit_price);
          if(display.note){display.note.textContent=line.discount_label||'';display.note.hidden=!line.discount_label;}
        }
        for(const item of calculated){
          if(item.autoQuantity&&(state.document.annexure_quantity||inputs.find(entry=>entry.input===item.input)?.modified))continue;
          if(item.path==='amount_in_words'&&(state.document.amount_in_words||inputs.find(entry=>entry.input===item.input)?.modified))continue;
          const value=item.path.split('.').reduce((target,key)=>target[key],result.totals);
          if(item.input){item.input.value=value;if(item.input.tagName==='TEXTAREA')fitText(item.input);}
          else item.node.textContent=item.accounting?Number(value).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):(item.amount?({USD:'$ ',INR:'\u20b9 ',AED:'AED ',GBP:'\u00a3 ',EUR:'\u20ac ',SGD:'S$ '})[state.document.currency]:'')+value;
        }
        setTotalsPending(false);
        status.classList.remove('error');
        status.textContent='Totals updated in '+state.document.currency+'. Use Update preview to save your changes.';
      }catch(error){
        if(version!==calculationVersion||issued)return;
        status.textContent='Totals not updated: '+error.message;status.classList.add('error');
      }
    },250);
  }
  function clearPrintUrl(){if(printUrl){URL.revokeObjectURL(printUrl);printUrl=null;}}
  const node = (tag, text, className) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (className) n.className = className;
    return n;
  };
  function valueOf(item) {
    // A saved value that is no longer on the list is kept until one is chosen.
    if(item.unlisted!==undefined&&!item.input.value)return item.unlisted;
    if(!item.primaryInput)return item.input.value;
    const primary=item.primaryInput.value, secondary=item.input.value;
    const gst=item.gstEditor;
    if(primary===item.initialPrimary&&secondary===item.initialSecondary&&
       (!gst||!gst.active||gst.input.value===gst.initialValue))return item.originalText;
    const value=[primary,secondary].filter(Boolean).join(item.separator);
    return gst?.active?window.orderLocations.withGst(value,gst.input.value.trim()):value;
  }
  function refreshGstEditor(){
    if(!gstEditor)return;
    const gst=gstEditor;
    const destination=inputs.find(item=>item.path==='order.destination')?.input.value||state.document.order.destination||'';
    const buyer=inputs.find(item=>item.path==='delivery.buyer_text');
    const buyerCountry=buyer?.buyerCountry?.value||'';
    const india=destination.trim().toUpperCase()==='INDIA';
    const strip=value=>value.split('\n').filter(line=>!/^\s*GST(?:IN|\s*(?:No\.?|Number))?\s*:/i.test(line)).join('\n');
    const address=(value,country)=>{
      const lines=window.orderLocations.addressOnly(value,country).split('\n').map(line=>line.trim().replace(/\s+/g,' ').toLowerCase()).filter(Boolean);
      return (lines.length>1?lines.slice(1):lines).join('\n');
    };
    const consigneeText=[gst.party.primaryInput.value,gst.party.input.value].filter(Boolean).join('\n');
    const different=buyer&&address(buyer.input.value,buyerCountry)!==address(consigneeText,destination);
    const separate=state.document.delivery.buyer_is_separate===true;
    // A separate Indian buyer keeps its own GST field. Otherwise GST is a line of
    // the consignee's contacts, directly below the country as on the printed PI.
    const ownField=india&&buyer&&buyerCountry.trim().toUpperCase()==='INDIA'&&(different||separate);
    if(ownField&&!gst.active){
      gst.input.value=window.orderLocations.gstNumber(consigneeText).replace(/^\*required$/i,'');
      gst.party.input.value=strip(gst.party.input.value);
      // Redraw the coloured copy behind the box; it still held the GST line,
      // which pushed every contact one row down.
      fitText(gst.party.input);
      gst.active=true;
    }else if(!ownField&&gst.active){
      const kept=[strip(gst.party.input.value)];
      if(india)kept.push('GST No.: '+(gst.input.value.trim()||'*required'));
      gst.party.input.value=orderContacts(kept.filter(Boolean).join('\n'));
      fitText(gst.party.input);
      gst.active=false;
    }
    if(!gst.active){gst.wrap.hidden=true;return;}
    if(gst.wrap.parentElement!==buyer.group)buyer.group.append(gst.wrap);
    gst.wrap.hidden=false;
    const missing=!gst.input.value.trim()||gst.input.value.trim().toLowerCase()==='*required';
    gst.indicator.hidden=!missing;
    gst.input.setAttribute('aria-invalid',String(missing));
  }
  // Same rules as contact_markers.py: prompt for each missing phone, PIC and
  // email, and drop the prompt once a value is entered beside it.
  const contactPatterns=[
    ['GST No.',/^(\s*GST(?:IN|\s*(?:No\.?|Number))?\s*:)(.*)$/i],
    ['Tel/Phone',/^(\s*(?:Tel(?:\/Phone)?|Telephone|Phone)\s*:)(.*)$/i],
    ['PIC',/^(\s*PIC\s*:)(.*)$/i],
    ['Email',/^(\s*E-?mail\s*:)(.*)$/i]
  ];
  function markMissingContacts(text){
    const lines=text?text.split('\n'):[];
    const destination=inputs.find(item=>item.path==='order.destination')?.input.value||state.document.order.destination||'';
    const buyer=inputs.find(item=>item.path==='delivery.buyer_text')?.input.value||'';
    const gstNeeded=destination.trim().toUpperCase()==='INDIA'&&!gstEditor?.active&&!window.orderLocations.gstNumber(buyer);
    contactPatterns.forEach(([label,pattern],index)=>{
      if(label==='GST No.'&&!gstNeeded)return;
      let found=false;
      lines.forEach((line,row)=>{
        const match=line.match(pattern);if(!match)return;
        found=true;
        const value=match[2].replace(/\*required/gi,'').trim();
        const missing=!value||(label==='Tel/Phone'&&value.replace(/\D/g,'').length<7);
        lines[row]=[match[1],value,missing?'*required':''].filter(Boolean).join(' ');
      });
      if(found)return;
      const later=lines.findIndex(line=>contactPatterns.slice(index+1).some(([,other])=>other.test(line)));
      lines.splice(later<0?lines.length:later,0,label+': *required');
    });
    return orderContacts(lines.join('\n'));
  }
  // Same order as contact_markers.py: Country, GST, Tel/Phone, PIC, Email.
  function orderContacts(text){
    const lines=text.split('\n'),rank=line=>contactPatterns.findIndex(([,pattern])=>pattern.test(line));
    const isCountry=line=>line.trim().toUpperCase()==='INDIA'||window.orderLocations.isCountry(line.trim());
    let country=lines.findLastIndex(line=>/^\s*Country\s*:/i.test(line));
    if(country<0)country=lines.findLastIndex(isCountry);
    const first=lines.findIndex(line=>rank(line)>=0),start=first<0?lines.length:first;
    const rest=lines.map((_,row)=>row).filter(row=>row!==country&&rank(lines[row])<0);
    return [...rest.filter(row=>row<start),...(country<0?[]:[country]),
      ...contactPatterns.flatMap((_,index)=>lines.map((__,row)=>row).filter(row=>rank(lines[row])===index)),
      ...rest.filter(row=>row>start)].map(row=>lines[row]).join('\n');
  }
  function setupGstEditor(){
    const party=inputs.find(item=>item.path==='delivery.consignee_text');
    if(!party?.primaryInput)return;
    const wrap=node('label',undefined,'pi-field pi-gst-field');
    const title=node('span','GST No.');
    const indicator=node('span','*Required','pi-gst-required');
    title.append(indicator);
    const input=node('input');input.type='text';input.setAttribute('aria-label','GST No.');
    wrap.append(title,input);
    gstEditor={party,wrap,input,indicator,active:false,initialValue:window.orderLocations.gstNumber(party.originalText).replace(/^\*required$/i,'')};
    party.gstEditor=gstEditor;
    input.oninput=()=>{
      status.textContent='Unsaved preview changes. Update preview to save your changes.';
      printFrame.hidden=true;paper.hidden=false;refreshGstEditor();
    };
    refreshGstEditor();
    party.initialPrimary=party.primaryInput.value;
    party.initialSecondary=party.input.value;
  }
  function contactWarnings(notify=false){
    const party=inputs.find(item=>item.path==='delivery.consignee_text');
    const separateBuyer=state.document.delivery.buyer_is_separate===true;
    const gstParty=separateBuyer?inputs.find(item=>item.path==='delivery.buyer_text'):party;
    const missing=[];
    const details=party?.input.value||'';
    const destination=inputs.find(item=>item.path==='order.destination')?.input.value||state.document.order.destination||'';
    for(const [label,pattern] of [
      ['GST No.',/^\s*GST(?:IN|\s*(?:No\.?|Number))?[ \t]*:[ \t]*(.*)$/im],
      ['Tel/Phone',/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone)[ \t]*:[ \t]*(.*)$/im],
      ['PIC',/^\s*PIC[ \t]*:[ \t]*(.*)$/im],
      ['Email',/^\s*E-?mail[ \t]*:[ \t]*(.*)$/im]
    ]){
      if(label==='GST No.'&&destination.trim().toUpperCase()!=='INDIA')continue;
      const value=label==='GST No.'&&gstEditor?.active?gstEditor.input.value.trim():(label==='GST No.'?(gstParty?.input.value||''):details).match(pattern)?.[1].trim()||'';
      if(!value||value.includes('*required')||(label==='Tel/Phone'&&value.replace(/\D/g,'').length<7))missing.push(label==='GST No.'&&separateBuyer?'Buyer GST No.':label);
    }
    if(notify&&missing.length){
      const message='Optional contact details missing: '+missing.join(', ')+'. PDF/Excel generation can continue.';
      status.textContent=message;status.classList.add('error');
      window.skuFeedback?.show(message,true);
    }
  }
  function fitText(input) {
    input.rows=Math.max(1,input.value.split('\n').length);
    input.style.height='auto';
    if(input.scrollHeight)input.style.height=input.scrollHeight+'px';
    input.syncRequiredHighlight?.();
  }
  function field(parent, label, value, path, multiline = false, type = "text", options = null) {
    const wrap = node("label", undefined, "pi-field");
    wrap.append(node("span", label));
    const unit=path.endsWith('.uom');
    const input = node(unit||options?'select':multiline ? "textarea" : "input");
    if (!multiline&&!unit&&!options) input.type = type;
    if(unit)for(const value of ['PCs','Lot','Kit','set']){const option=node('option',value==='set'?'Set':value);option.value=value;input.append(option);}
    if(options)for(const [optionValue,optionLabel] of options){const option=node('option',optionLabel);option.value=optionValue;input.append(option);}
    input.value = value ?? "";
    let unlisted;
    if(input.tagName==='SELECT'&&value&&input.value!==value){
      unlisted=value;
      const current=node('option',value+' (choose from list)');current.value='';current.disabled=true;
      input.querySelector('option[value=""]')?.remove();
      input.prepend(current);input.value='';
    }
    input.dataset.piField = path;
    input.setAttribute("aria-label", label);
    if (path === 'order.destination') {
      input.setAttribute('list', 'orderCountries');
      input.setAttribute('autocomplete', 'off');
      input.onchange = () => {
        input.value = input.value.trim().toUpperCase();
        const consignee = inputs.find(item => item.path === 'delivery.consignee_text');
        if (consignee) {
          let value=window.orderLocations.countryBlock(valueOf(consignee), input.value, [state.document.order.destination]);
          if(input.value!=='INDIA')value=window.orderLocations.withGst(value,'');
          if(consignee.primaryInput){const [primary,secondary]=window.orderLocations.partyParts(value,input.value);consignee.primaryInput.value=primary;consignee.input.value=secondary;}
          else consignee.input.value=value;
          if(consignee.primaryInput)consignee.input.value=markMissingContacts(consignee.input.value);
          fitText(consignee.input);
          refreshGstEditor();
          contactWarnings();
        }
      };
    }
    if (multiline) input.rows = path.startsWith("delivery.") ? 9 : 3;
    if (type === "number") {
      input.min = "0";
      input.step = path.endsWith("quantity") ? "1" : "0.01";
    }
    input.oninput = () => {
      const entry=inputs.find(item=>item.input===input);if(entry)entry.modified=true;
      if(multiline)fitText(input);
      status.textContent =
        "Unsaved preview changes. Update preview to review calculated totals and the printed page.";
      printFrame.hidden = true;
      paper.hidden = false;
      if(path.endsWith('.line_total')){
        const base=path.slice(0,-'line_total'.length);
        const quantity=Number(inputs.find(item=>item.path===base+'quantity')?.input.value);
        const price=inputs.find(item=>item.path===base+'unit_price');
        if(quantity>0&&price&&Number.isFinite(Number(input.value)))price.input.value=(Number(input.value)/quantity).toFixed(2);
      }
      if(path.endsWith('.uom'))updateRateHeading();
      if(path==='shipping_charges'||path==='bank_charges'||/^lines\.\d+\.(quantity|unit_price|line_total|uom)$/.test(path))scheduleCalculation();
      refreshGstEditor();
      contactWarnings();
    };
    wrap.append(input);
    parent.append(wrap);
    inputs.push({ input, path, unlisted });
    return input;
  }
  function partyField(parent, value, path, initialBuyerCountry='') {
    const group=node('div',undefined,'pi-party-editor');parent.append(group);
    if(path!=='delivery.consignee_text'){
      let buyerCountry;
      if(path==='delivery.buyer_text'){
        const countryWrap=node('label',undefined,'pi-field pi-buyer-country');
        countryWrap.append(node('span','Buyer country'));
        buyerCountry=node('input');buyerCountry.type='text';buyerCountry.setAttribute('list','orderCountries');
        buyerCountry.setAttribute('aria-label','Buyer country');
        const explicit=value.match(/^\s*Country[ \t]*:[ \t]*(.*)$/im);
        buyerCountry.value=initialBuyerCountry||explicit?.[1]?.trim()||value.split('\n').slice(1).map(line=>line.trim()).find(line=>window.orderLocations.isCountry(line)||line.toUpperCase()==='INDIA')||(state.document.order.destination==='INDIA'?'INDIA':'');
        buyerCountry.dataset.previousCountry=buyerCountry.value||state.document.order.destination||'';
        countryWrap.append(buyerCountry);group.append(countryWrap);
      }
      const input=field(group,path==='delivery.buyer_text'?'Buyer details':'Notify details',value,path,true);
      inputs.at(-1).group=group;
      if(path==='delivery.buyer_text'){
        const surface=node('div',undefined,'pi-contact-surface');
        const mirror=node('div',undefined,'pi-contact-mirror');
        mirror.setAttribute('aria-hidden','true');
        input.replaceWith(surface);surface.append(mirror,input);
        input.syncRequiredHighlight=()=>{
          surface.classList.toggle('pi-contact-highlighted',input.value.includes('*required'));
          const parts=input.value.split('*required');mirror.replaceChildren();
          parts.forEach((part,index)=>{mirror.append(document.createTextNode(part));if(index<parts.length-1)mirror.append(node('span','*required'));});
          mirror.scrollTop=input.scrollTop;
        };
        input.addEventListener('scroll',()=>{mirror.scrollTop=input.scrollTop;});
      }
      if(buyerCountry){
        buyerCountry.oninput=()=>refreshGstEditor();
        buyerCountry.onchange=()=>{
          const previous=buyerCountry.dataset.previousCountry||state.document.order.destination||'';
          const country=buyerCountry.value.trim().toUpperCase();buyerCountry.value=country;
          const recoded=window.orderLocations.phoneBlockForCountry(input.value,previous,country);
          const lines=recoded.split('\n').filter((line,index)=>!index||(!/^\s*Country\s*:/i.test(line)&&!window.orderLocations.isCountry(line.trim())));
          const contact=lines.findIndex((line,index)=>index>0&&/^\s*(?:Tel(?:\/Phone)?|Telephone|Phone|PIC|E-?mail)\s*:/i.test(line));
          if(country)lines.splice(contact<0?lines.length:contact,0,country);
          input.value=lines.join('\n');input.oninput();
          buyerCountry.dataset.previousCountry=country;
        };
        input.addEventListener('input',()=>{
          const explicit=input.value.match(/^\s*Country[ \t]*:[ \t]*(.*)$/im);
          buyerCountry.value=explicit?.[1]?.trim()||input.value.split('\n').slice(1).map(line=>line.trim()).find(line=>window.orderLocations.isCountry(line)||line.toUpperCase()==='INDIA')||buyerCountry.value;
          buyerCountry.dataset.previousCountry=buyerCountry.value||state.document.order.destination||'';
          refreshGstEditor();
        });
        if(inputs.at(-1)?.path==='delivery.buyer_text')inputs.at(-1).buyerCountry=buyerCountry;
      }
      fitText(input);return input;
    }
    const [primary,secondary]=window.orderLocations.partyParts(value,state.document.order.destination);
    const primaryInput=field(group,'Company / address details',primary,path+'.primary',true);inputs.pop();
    const input=field(group,'Country / GST / contact details',secondary,path,true);
    input.parentElement.classList.add('pi-contact-details');
    const surface=node('div',undefined,'pi-contact-surface');
    const mirror=node('div',undefined,'pi-contact-mirror');
    mirror.setAttribute('aria-hidden','true');
    input.replaceWith(surface);surface.append(mirror,input);
    input.syncRequiredHighlight=()=>{
      surface.classList.toggle('pi-contact-highlighted',input.value.includes('*required'));
      const parts=input.value.split('*required');
      mirror.replaceChildren();
      parts.forEach((part,index)=>{
        mirror.append(document.createTextNode(part));
        if(index<parts.length-1)mirror.append(node('span','*required'));
      });
      mirror.scrollTop=input.scrollTop;
    };
    input.addEventListener('scroll',()=>{mirror.scrollTop=input.scrollTop;});
    // Leaving the field restores the prompt for any contact that was cleared.
    input.addEventListener('change',()=>{input.value=markMissingContacts(input.value);fitText(input);contactWarnings();});
    const entry=inputs.at(-1);
    entry.primaryInput=primaryInput;
    entry.group=group;
    entry.initialPrimary=primaryInput.value;
    entry.initialSecondary=input.value;
    entry.originalText=value;
    const boundary=value.indexOf(secondary,primary.length);
    entry.separator=boundary>=primary.length?value.slice(primary.length,boundary):'\n';
    if(!/^\s*$/.test(entry.separator))entry.separator='\n';
    fitText(primaryInput);fitText(input);
    return input;
  }
  function image(parent, name) {
    const img = node("img");
    img.src = "data:image/png;base64," + state.document.assets[name];
    img.alt = name.replace(".png", "").replaceAll("_", " ");
    parent.append(img);
  }
  function collect() {
    const doc = state.document;
    const data = {date:doc.date,prepared_phone:doc.prepared_phone||'',order:{},delivery:{},shipping_charges:doc.totals.shipping,bank_charges:doc.totals.bank_charges||'0.00',
      lines:doc.totals.lines.map(line=>Object.fromEntries(["id","sku","description","hsn_code","item_condition","uom","quantity","unit_price"].map(key=>[key,line[key]])))};
    for(const item of inputs){if(item.path.endsWith('.line_total')||(item.input.dataset.discountedRate==='true'&&item.path.endsWith('.unit_price'))||(item.path==='annexure_quantity'&&!item.modified&&!doc.annexure_quantity)||(item.path==='amount_in_words'&&!item.modified&&!doc.amount_in_words))continue;const keys=item.path.split('.');let target=data;for(const key of keys.slice(0,-1))target=target[key];target[keys.at(-1)]=valueOf(item);}
    if(String(data.shipping_charges).trim().toLowerCase()==='free')data.shipping_charges='0.00';
    return data;
  }
  function changes(){
    const full=collect(), patch={};
    for(const item of inputs){
      if(item.path.endsWith('.line_total')||item.input.readOnly||
        (item.input.dataset.discountedRate==='true'&&item.path.endsWith('.unit_price')))continue;
      const value=valueOf(item);
      if(savedValues.get(item.path)===value)continue;
      const [section,key]=item.path.split('.');
      if(section==='lines'){patch.lines=full.lines;continue;}
      if(section==='order'||section==='delivery'){
        (patch[section]??={})[key]=value;
      }else patch[section]=value;
    }
    if(String(patch.shipping_charges).toLowerCase()==='free')patch.shipping_charges='0.00';
    return patch;
  }
  function requireNumbers(){
    // The server would otherwise print the last saved value for an empty field.
    for(const item of inputs){
      const key=item.path.match(/^lines\.(\d+)\.(quantity|unit_price)$/);
      if(!key||item.input.readOnly)continue;
      const value=item.input.value.trim(),number=Number(value);
      if(value&&Number.isFinite(number)&&(key[2]==='quantity'?number>0:number>=0))continue;
      const failure=new Error(`Enter a valid ${key[2]==='quantity'?'quantity':'unit price'} for item ${Number(key[1])+1}.`);
      failure.input=item.input;throw failure;
    }
  }
  async function save(forGeneration=false){
    requireNumbers();
    const base=state.base;
    state={...await api(base+'/'+state.preview_id+(forGeneration?'?for_generation=1':''),json('PUT',changes())),base};
    onSaved(state.document);
    render();
  }
  // Fields are locked while a request runs: typing during a save would be lost
  // when the page redraws, and typing during a print would be missing from it.
  function lockFields(locked){if(paper)paper.inert=locked;}
  async function run(callback){
    if(busy)return;busy=true;lockFields(true);status.classList.remove('error');host.setAttribute('aria-busy','true');
    toolbar.querySelectorAll('button').forEach(button=>button.disabled=true);
    try{await callback();}catch(error){status.textContent=error.message;status.classList.add('error');lockFields(false);(error.input||status).focus();if(error.details?.code==='exwork_india_required')window.alert(error.message);window.skuFeedback?.show(error.message,true);}
    finally{busy=false;lockFields(false);host.setAttribute('aria-busy','false');status.classList.remove('is-generating');toolbar.querySelectorAll('button').forEach(button=>button.disabled=false);}
  }
  function button(label,callback,primary=false){
    const control=node('button',label,'btn-sm'+(primary?' btn-add':''));control.type='button';control.dataset.action=label.toLowerCase().replaceAll(' ','-');
    control.disabled=busy;control.onclick=()=>run(callback);toolbar.append(control);
  }
  function render(){
    if(calculationTimer)clearTimeout(calculationTimer);calculationVersion++;calculated=[];
    host.replaceChildren();host.hidden=false;inputs=[];rateHeaders=[];lineDisplays=[];gstEditor=null;
    toolbar=node('div',undefined,'pi-preview-toolbar');host.append(toolbar);
    button('Close preview',async()=>{host.hidden=true;await onClosed();});
    if(!issued){
      button('Update preview',save);
      button('Edit invoice',async()=>{printFrame.hidden=true;paper.hidden=false;});
      button('PDF print preview',async()=>{
        requireNumbers();
        contactWarnings(true);
        const response=await fetch(state.base+'/'+state.preview_id+'/print',json('POST',collect()));
        if(!response.ok){
          let error=null;
          try{error=await response.json();}catch{ /* An upstream error page may be HTML. */ }
          const failure=new Error(error?.error||`Unable to open print preview (HTTP ${response.status}).`);failure.details=error;throw failure;
        }
        const blob=await response.blob();clearPrintUrl();printUrl=URL.createObjectURL(blob);
        paper.hidden=true;printFrame.hidden=false;printFrame.src=printUrl;
        status.textContent='Print preview of current edits. Use Update preview to save changes.';
      });
    }
    for(const format of ['xlsx','pdf'])button('Generate '+format.toUpperCase(),async()=>{
      contactWarnings(true);
      if(!issued){
        await save(true);
        const previewId=state.preview_id, issueUrl=state.base.replace('/preview','/issue');
        status.classList.add('is-generating');
        status.textContent='Generating PI… Confirming its number and preparing PDF and Excel.';
        let result=await api(issueUrl,json('POST',{preview_id:previewId}));
        while(result.status==='waiting'){
          status.textContent=result.message||'Another PI is being generated. Waiting for it to finish…';
          await new Promise(resolve=>setTimeout(resolve,result.retry_after_ms||1000));
          if(!state||state.preview_id!==previewId)return;
          result=await api(issueUrl,json('POST',{preview_id:previewId}));
        }
        issued=result;
        state.document.reference=result.reference;
        state.document.order.pi_reference=result.reference;
        state.document.reference_pending=false;
        for(const section of state.layout.sections)for(const row of section.rows)for(const cell of row){
          if(cell.field==='order.pi_reference'){cell.value=result.reference;cell.text=result.reference;}
        }
        clearPrintUrl();
        await onIssued(issued);render();
      }
      await window.downloadPiFile(issued[format+'_url'],issued[format+'_filename']);
    },true);
    status=node('p',issued?'PI '+issued.reference+' issued. Both downloads use this saved invoice.':state.document.reference_pending?'Preview only — the PI number is assigned when Generate PDF or Generate XLSX succeeds.':'Edit fields directly below, then review the PDF print preview. Changes apply to this PI only.','pi-preview-status');
    status.role='status';status.tabIndex=-1;host.append(status);
    const scroll=node('div',undefined,'pi-paper-scroll');paper=node('article',undefined,'pi-paper');scroll.append(paper);host.append(scroll);
    printFrame=node('iframe');printFrame.title='Exact PI PDF print preview';printFrame.className='pi-print-frame';printFrame.hidden=true;host.append(printFrame);
    renderGrid();
    lockFields(busy);
    setupGstEditor();
    if(issued&&gstEditor)gstEditor.input.disabled=true;
    savedValues=new Map(inputs.map(item=>[item.path,valueOf(item)]));
    contactWarnings();
  }
  function renderGrid() {
    const doc = state.document;
    const symbol = ({USD:'$',INR:'\u20b9',AED:'AED',GBP:'\u00a3',EUR:'\u20ac',SGD:'S$'})[doc.currency];
    const headerBox = node("div", undefined, "pi-header-box");
    const branding = node("div", undefined, "pi-branding");
    image(branding, "header.png");headerBox.append(branding);paper.append(headerBox);
    let annexurePaper=null;
    function footer(parent,includeAddress=true,includeLegal=false){
      const signatures=node('div',undefined,'pi-signatures');
      image(signatures,'payment_options.jpg');image(signatures,'signature.png');
      const box=node('div',undefined,'pi-footer-box');box.append(signatures);
      if(includeAddress&&state.layout.shipping_notice)box.append(node('div',state.layout.shipping_notice,'pi-shipping-notice'));
      if(includeAddress){
        const strip=node('div',undefined,'pi-office-address-strip');
        const officeAddresses=state.layout.office_addresses||state.document.company?.office_addresses||[];
        for(const address of officeAddresses.slice(0,3)){
          const item=node('div',undefined,'pi-office-address');
          const pin=node('span',undefined,'pi-office-pin');pin.setAttribute('aria-hidden','true');
          item.append(pin,node('p',address));strip.append(item);
        }
        box.append(strip);
      }
      if(includeLegal)box.append(node('div',state.layout.legal_notice,'pi-legal-notice'));
      parent.append(box);
    }
    for (const section of state.layout.sections) {
      if(section.annexure&&!annexurePaper){
        footer(paper);
        annexurePaper=node('div',undefined,'pi-annexure-page');
        annexurePaper.setAttribute('role','region');annexurePaper.setAttribute('aria-label','Annexure-1 product list');
        const annexureHeader=node('div',undefined,'pi-header-box');
        const annexureBranding=node('div',undefined,'pi-branding');image(annexureBranding,'header.png');
        annexureHeader.append(annexureBranding);annexurePaper.append(annexureHeader);paper.append(annexurePaper);
      }
      const table = node("table", undefined, "pi-company-grid pi-grid-" + section.name + (section.name === "bank" ? " pi-preview-totals" : "") + (section.name === "items" && doc.pi_format !== 'bulk' && doc.totals.lines.length <= 4 ? " pi-roomy-items" : "") + (section.name === "items" && section.rows.length === 2 ? " pi-single-item" : "") + (section.name === "items" && doc.pi_format !== 'bulk' && doc.totals.lines.length === 1 ? " pi-single-sku" : ""));
      const columns = node("colgroup");
      const widths=section.widths||state.layout.widths;
      const width = widths.reduce((a, b) => a + b, 0);
      for (const size of widths) { const col = node("col"); col.style.width = (100 * size / width) + "%"; columns.append(col); }
      table.append(columns);
      const body = node("tbody");
      for (const [rowIndex,row] of section.rows.entries()) {
        if (row.every(cell => cell.preview_hidden)) continue;
        const tr = node("tr");
        if(section.row_heights)tr.style.height=section.row_heights[rowIndex]*1.1+'px';
        for (const cell of row) {
          if (section.name === "parties" && cell.placeholder) continue;
          const td = node("td", undefined, "pi-cell-" + (cell.style || "normal")); td.colSpan = cell.span;
          if (cell.rowspan) td.rowSpan = cell.rowspan;
          if (cell.calculated || cell.discounted_rate) td.classList.add('pi-calculated');
          if (cell.total_cell) td.classList.add('pi-total-cell');
          if (cell.center) td.classList.add('pi-cell-center');
          if (cell.nowrap) td.classList.add('pi-nowrap');
          if (cell.open_left) td.classList.add('pi-open-left');
          if (cell.open_right) td.classList.add('pi-open-right');
          if (cell.line_top) td.classList.add("pi-border-top");
          if (cell.line_bottom) td.classList.add("pi-border-bottom");
          if (cell.editor_rows) td.rowSpan = cell.editor_rows;
          if (cell.party) {
            if(cell.bottom_contacts)td.classList.add('pi-consignee-cell');
            partyField(td,cell.editor_value??cell.value,cell.field,cell.buyer_country||'');
          } else if (cell.field) {
            const amount = cell.style.includes("amount") && !cell.free;
            const input = field(td, cell.label || (amount ? symbol : cell.aria || cell.field.split(".").at(-1).replaceAll("_", " ")), cell.free ? 'Free' : cell.value, cell.field, cell.multiline, cell.free ? 'text' : cell.type || "text", cell.options || null);
            if(cell.discounted_rate){
              input.readOnly=true;input.value=shownRate(input.value);input.dataset.discountedRate='true';input.title='Discounted rate per item. Edit the order item price before applying the discount.';
              const index=Number(cell.field.split('.')[1]);
              let display=lineDisplays.find(item=>item.index===index);
              if(!display){display={index};lineDisplays.push(display);}
              display.rate=input;
            }
            if(cell.calculated)calculated.push({path:cell.calculated,input,autoQuantity:cell.auto_quantity});
            if(cell.auto_quantity){input.maxLength=200;input.title='Edit the displayed total quantity. Clear to restore the automatic total.';}
            if (cell.readonly) { input.readOnly = true; input.title = cell.field==='order.pi_reference'?'The PI number is confirmed from the database when you generate PDF or Excel.':cell.field?.endsWith('.line_total')?'Calculated after discount. Edit quantity or unit price to change this amount.':cell.field?.startsWith('lines.')?'Lookup SKU details can only be edited by Admins and Sales TLs.':'Shared HSN code managed in Configuration'; }
            if (!cell.label && !amount) td.lastChild.classList.add("pi-unlabelled");
            if (cell.editor_rows) input.rows = 12;
            else if (cell.multiline) input.rows = cell.field.startsWith("delivery.") ? 5 : 2;
            if (cell.field === 'terms') {
              input.rows = Math.max(5, String(cell.value).split('\n').length);
              const view = node('div', undefined, 'pi-terms-view');
              const label = 'RETURN AND REFUND POLICY';
              const renderTerms = () => {
                view.replaceChildren();
                const value = input.value;
                const index = value.indexOf(label);
                if (index < 0) { view.textContent = value; return; }
                view.append(document.createTextNode(value.slice(0, index)));
                const link = node('a', label, 'pi-return-policy-link');
                link.href = 'https://aeliyamarinetech.com/pages/return-and-refund-policy';
                link.target = '_blank';
                link.rel = 'noopener noreferrer';
                view.append(link, document.createTextNode(value.slice(index + label.length)));
              };
              renderTerms();
              input.hidden = true;
              input.parentNode.append(view);
              view.addEventListener('click', event => {
                if (event.target.closest('a') || issued) return;
                view.hidden = true;
                input.hidden = false;
                fitText(input);
                input.focus();
              });
              input.addEventListener('blur', () => {
                renderTerms();
                input.hidden = true;
                view.hidden = false;
              });
            }
            if (cell.uom_field) {field(td, "UOM", cell.uom==='Set'?'set':cell.uom, cell.uom_field);td.classList.add("pi-quantity-cell");}
            else if(cell.uom){const wrap=td.lastChild;wrap.classList.add('pi-quantity-inline');wrap.append(node('span',cell.uom,'pi-quantity-uom'));}
            if (cell.discount_note) {
              const note=node('small',cell.discount_note);td.append(note);
              const index=Number(cell.field.split('.')[1]);
              let display=lineDisplays.find(item=>item.index===index);
              if(!display){display={index};lineDisplays.push(display);}
              display.note=note;
            }
          } else {
            const content=node('div',undefined,'pi-cell-text');let value=content;
            if(cell.accounting){
              content.classList.add('pi-accounting');
              value=node('span',Number(cell.text).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}));
              content.append(node('span',symbol),value);
            }else content.textContent=(cell.style.includes('amount')?symbol+' ':'')+cell.text;
            td.append(content);
            if(cell.rate_heading){content.classList.add('pi-rate-heading');rateHeaders.push(content);}
            if(cell.calculated)calculated.push({path:cell.calculated,node:value,amount:!cell.accounting&&cell.style.includes('amount'),accounting:cell.accounting});
          }
          tr.append(td);
        }
        body.append(tr);
      }
      table.append(body);(section.annexure?annexurePaper:['title','header'].includes(section.name)?headerBox:paper).append(table);
    }
    footer(annexurePaper||paper,!annexurePaper,true);
    for(const textarea of host.querySelectorAll('textarea'))fitText(textarea);
    if (issued) for (const { input, primaryInput } of inputs) {input.disabled = true;if(primaryInput)primaryInput.disabled=true;}
  }
  return {
    open(data, base) {
      clearPrintUrl();
      state = { ...data, base };
      issued = null;
      render();
      host.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    removeIssued(invoiceId) {
      if(issued?.id===invoiceId)this.reset();
    },
    reset() {
      if(calculationTimer)clearTimeout(calculationTimer);calculationVersion++;
      clearPrintUrl();
      host.hidden = true;
      host.replaceChildren();
      state = null;
      issued = null;
    },
  };
};
