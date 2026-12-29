// Keep profile details separate from the team-management form.
(() => {
  const byId = id => document.getElementById(id);
  const message = (id, text, ok = false) => { const node = byId(id); node.textContent = text; node.className = ok ? 'success' : 'error'; };
  let photo = '';
  async function request(url, options) {
    const response = await fetch(url, options); const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Unable to complete this request.'); return data;
  }
  async function load() {
    const user = await request('/api/profile'); photo = user.profile_photo || '';
    byId('hdrUser').textContent = user.username; byId('profileName').textContent = user.username;
    byId('username').value = user.username; byId('email').value = user.email;
    byId('phoneCode').value = user.phone_country_code; byId('phoneNumber').value = user.phone_number;
    byId('department').textContent = user.department || 'Not assigned'; byId('supervisor').textContent = user.supervisor || 'Unassigned';
    byId('role').textContent = user.role_label; byId('userId').textContent = user.id;
    byId('photoPreview').src = photo || '/static/profile/avatar.svg';
  }
  byId('profileForm').onsubmit = async event => {
    event.preventDefault();
    try { await request('/api/profile', {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:byId('username').value.trim(),email:byId('email').value.trim(),phone_country_code:byId('phoneCode').value.trim(),phone_number:byId('phoneNumber').value.trim(),profile_photo:photo})}); message('message','Profile saved.',true); byId('profileName').textContent=byId('username').value.trim(); byId('hdrUser').textContent=byId('username').value.trim(); }
    catch (error) { message('message',error.message); }
  };
  byId('photoFile').onchange = event => {
    const file=event.target.files[0]; if(!file)return;
    const reader=new FileReader(); reader.onload=()=>{photo=reader.result;byId('photoPreview').src=photo;}; reader.readAsDataURL(file);
  };
  byId('removePhoto').onclick=()=>{photo='';byId('photoPreview').src='/static/profile/avatar.svg';};
  byId('passwordForm').onsubmit=async event=>{
    event.preventDefault();
    try{await request('/api/change-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({current:byId('currentPassword').value,new_password:byId('newPassword').value})});event.target.reset();message('passwordMessage','Password changed.',true);}
    catch(error){message('passwordMessage',error.message);}
  };
  // Reveal either password field on demand, then restore masking on the next click.
  document.querySelectorAll('.password-toggle').forEach(button=>button.onclick=()=>{
    const input=byId(button.dataset.passwordTarget), visible=input.type==='password';
    input.type=visible?'text':'password'; button.textContent=visible?'Hide':'Show';
    button.setAttribute('aria-label',`${visible?'Hide':'Show'} ${button.dataset.passwordTarget==='currentPassword'?'current':'new'} password`);
    button.setAttribute('aria-pressed',String(visible));
  });
  load().catch(error=>message('message',error.message));
})();
